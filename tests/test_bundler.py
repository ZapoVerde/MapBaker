"""
@file scripts/tests/test_bundler.py
@stamp 2026-01-24T12:30:00Z
@test-target scripts/baking/bundler.py
@description Unit/Integration test for the Composite Bundler.
             Verifies that the GSALPAK binary format is generated correctly,
             ensuring Header Magic, Index Offsets, and Payload Data are byte-perfect.
@criticality Critical
             1. Streaming Integrity: Incorrect offsets will cause the Game Client to crash or load garbage.
             2. Data Loss Prevention: Ensures all inputs (Visual/Physics/Vectors) actually make it into the file.
@testing-layer Unit
@contract
  assertions:
    purity: stateful (uses temp filesystem)
    state_ownership: [filesystem]
    external_io: [file_read, file_write]
"""

import pytest
import struct
import os
import sys

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from baking import bundler
    import binary_utils
except ImportError:
    bundler = None

# --- CONSTANTS ---
PAK_MAGIC = b'GSALPAK'
# Index Stride: type(B), lx(B), ly(B), res(B), offset(I), length(I), pad(20x) -> 32 bytes
INDEX_STRIDE = 32

@pytest.mark.skipif(bundler is None, reason="Bundler module not available")
class TestCompositeBundler:

    def test_bundle_creation_and_integrity(self, tmp_path):
        """
        Creates a dummy tile directory, packs it, and manually parses the result
        to verify the binary structure matches Spec A10.
        """
        # 1. Setup Mock Inputs
        tile_dir = tmp_path / "temp_tile"
        tile_dir.mkdir()
        
        # Create Dummy Visual (100 bytes of 0xFF)
        vis_path = tile_dir / "visual.webp"
        vis_data = b'\xFF' * 100
        vis_path.write_bytes(vis_data)
        
        # Create Dummy Heightmap (50 bytes of 0xEE)
        hgt_path = tile_dir / "heightmap.bin"
        hgt_data = b'\xEE' * 50
        hgt_path.write_bytes(hgt_data)
        
        # Create Dummy Vector components (to trigger VPAK generation)
        (tile_dir / "buildings.bin").write_bytes(b'\xAA' * 20)
        (tile_dir / "rubble.bin").write_bytes(b'\xBB' * 20)
        (tile_dir / "building_index.bin").write_bytes(b'\xCC' * 20)
        
        output_pak = tmp_path / "test.pak"
        
        # 2. Run Bundler
        success = bundler.pack_composite_bundle(
            str(tile_dir),
            str(vis_path),
            str(hgt_path),
            str(output_pak)
        )
        
        assert success is True, "Bundler returned False"
        assert output_pak.exists(), "Output file not created"
        
        # 3. Validation Analysis
        with open(output_pak, 'rb') as f:
            # A. Header Check
            magic, ver, type_id, count, total_payload = binary_utils.read_header(f)
            
            assert magic == PAK_MAGIC
            assert type_id == 10 # Composite Bundle ID
            assert count == 3    # Visual + Height + Vector
            
            # B. Index Parsing
            # Header is 32 bytes. Index starts immediately after.
            f.seek(32)
            
            # We expect 3 entries. Let's read them into a list.
            entries = []
            for _ in range(count):
                # Unpack first 12 bytes of the 32-byte entry
                # type(1), lx(1), ly(1), res(1), offset(4), length(4)
                chunk = f.read(12)
                _pad = f.read(20) # Skip padding
                
                t_id, lx, ly, res, offset, length = struct.unpack('<BBBBII', chunk)
                entries.append({
                    'type': t_id,
                    'offset': offset,
                    'length': length
                })
            
            # C. Payload Verification
            
            # Check Visuals (Type 0)
            vis_entry = next(e for e in entries if e['type'] == 0)
            assert vis_entry['length'] == 100
            f.seek(vis_entry['offset'])
            assert f.read(100) == vis_data
            
            # Check Heightmap (Type 2)
            hgt_entry = next(e for e in entries if e['type'] == 2)
            assert hgt_entry['length'] == 50
            f.seek(hgt_entry['offset'])
            assert f.read(50) == hgt_data
            
            # Check Vectors (Type 3)
            # Vectors are wrapped in a VPAK, so we just check it exists and has content
            vec_entry = next(e for e in entries if e['type'] == 3)
            assert vec_entry['length'] > 60 # Header + Index + data
            f.seek(vec_entry['offset'])
            # Check internal VPAK magic
            assert f.read(8) == b'GSALVPAK'

    def test_bundler_graceful_missing_files(self, tmp_path):
        """
        Verifies that the bundler skips missing inputs without crashing.
        """
        tile_dir = tmp_path / "empty_tile"
        tile_dir.mkdir()
        output_pak = tmp_path / "empty.pak"
        
        # Pass non-existent paths
        success = bundler.pack_composite_bundle(
            str(tile_dir),
            str(tmp_path / "missing.webp"),
            str(tmp_path / "missing.bin"),
            str(output_pak)
        )
        
        # Should return False because no entries were added
        assert success is False
        assert not output_pak.exists()