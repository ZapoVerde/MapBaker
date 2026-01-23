"""
@file scripts/verify_assets.py
@stamp 2025-12-29T17:30:00+08:00
@architectural-role Quality Assurance
@description Audits generated binary assets for Spec A5/A10 compliance.
             Validates headers, magic bytes, file sizes, and internal struct alignment.
             Uses the authoritative 'binary_utils' library for header parsing.
@core-principles
  1. SINGLE TRUTH: Uses binary_utils to define the header structure.
  2. NON-DESTRUCTIVE: Reads files in 'rb' mode only.
  3. SPEC COMPLIANCE: Enforces A2 Universal Header rules.
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem]
    external_io: [file_read, stdout]
"""

import os
import sys
import struct
import argparse

# Ensure imports
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import theatre_lib as lib
import binary_utils

# --- SPECIFICATION CONSTANTS ---
MAGIC_MAP = {
    b'GSALBLDG': 'Building Geometry',
    b'GSALIDX_': 'Building Index',
    b'GSALRUBL': 'Rubble Manifest',
    b'GSALHMAP': 'Heightmap',
    b'GSALPAK\x00': 'Satellite Bundle',
    b'GSALVPAK': 'Vector Bundle'
}

def validate_binary(path):
    """
    Checks A5 Universal Header validity and file integrity using binary_utils.
    """
    size = os.path.getsize(path)
    if size < binary_utils.HEADER_SIZE:
        print(f"   ❌ [FAIL] {os.path.basename(path)}: Too small ({size} bytes)")
        return False
        
    try:
        with open(path, 'rb') as f:
            # Use the shared library to read the header
            magic, ver, type_id, count, payload_size = binary_utils.read_header(f)
        
        # 1. Magic Check
        if magic not in MAGIC_MAP:
            # Clean up null bytes for printing
            safe_magic = magic.replace(b'\x00', b'.').decode('utf-8', errors='ignore')
            print(f"   ❌ [FAIL] {os.path.basename(path)}: Invalid Magic '{safe_magic}'")
            return False
            
        # 2. Payload Size Check
        # Total File Size = Header Size + Payload Size
        expected_total = binary_utils.HEADER_SIZE + payload_size
        
        if size != expected_total:
            print(f"   ❌ [FAIL] {os.path.basename(path)}: Size Mismatch. Header says {expected_total}, Disk says {size}")
            return False
            
        # 3. Item Count Heuristics (Optional)
        # e.g., Index file width = count. Payload should be count * 32.
        if magic == b'GSALIDX_':
            # Index Entry is 32 bytes (defined in packer.py)
            expected_payload = count * 32
            if payload_size != expected_payload:
                print(f"   ⚠️  [WARN] {os.path.basename(path)}: Index count {count} * 32 ({expected_payload}) != payload {payload_size}")

        print(f"   ✅ [PASS] {os.path.basename(path):<25} | Type: {MAGIC_MAP[magic]:<18} | Items: {count:<6} | Size: {size/1024:.1f} KB")
        return True

    except struct.error:
        print(f"   ❌ [FAIL] {os.path.basename(path)}: Header Malformed")
        return False
    except Exception as e:
        print(f"   ❌ [FAIL] {os.path.basename(path)}: Error {e}")
        return False

def validate_texture(path):
    """
    Simple check for KTX2 header.
    """
    with open(path, 'rb') as f:
        magic = f.read(12)
        
    # KTX2 Magic: «KTX 20»\r\n\x1A\n
    expected = b'\xABKTX 20\xBB\r\n\x1A\n'
    if magic == expected:
        print(f"   ✅ [PASS] {os.path.basename(path):<25} | Type: KTX2 Texture       | Valid Header")
        return True
    else:
        print(f"   ❌ [FAIL] {os.path.basename(path)}: Invalid KTX2 Magic")
        return False

def run_audit(theatre_id):
    try:
        manifest = lib.load_manifest(theatre_id)
        base_dir = manifest['base_path']
    except Exception as e:
        print(f"❌ Could not load manifest: {e}")
        return

    print(f"\n🔍 ASSET AUDIT: {manifest['name']}")
    print("-" * 80)

    # 1. Global Assets
    print("--- Global Assets ---")
    files = {
        'heightmap_global.bin': validate_binary,
        'monolith.ktx2': validate_texture
    }
    
    for fname, validator in files.items():
        fpath = os.path.join(base_dir, fname)
        if os.path.exists(fpath):
            validator(fpath)
        else:
            # monolith.ktx2 might be missing if we haven't run compression yet
            # monolith_raw.png is not a runtime asset, so skipping it here
            pass 

    # 2. Tile Assets (Sample)
    # Check the 'temp' directory or 'bundles' depending on pipeline state.
    # The new pipeline bundles directly.
    print("\n--- Bundles (Sampling) ---")
    bundle_dir = os.path.join(base_dir, "bundles", "composite", "16")
    
    if os.path.exists(bundle_dir):
        count = 0
        for f in os.listdir(bundle_dir):
            if f.endswith('.pak'):
                validate_binary(os.path.join(bundle_dir, f))
                count += 1
                if count >= 5: break
        if count == 0:
            print("   ⚠️  No bundles found.")
    else:
         print("   ⚠️  Bundle directory missing.")

    print("-" * 80)
    print("Audit Complete.\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Grid Salvo Asset Auditor")
    parser.add_argument("theatre_id", help="Theatre ID")
    args = parser.parse_args()
    
    run_audit(args.theatre_id)