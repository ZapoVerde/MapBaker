"""
@file scripts/verify_assets.py
@stamp 2025-12-25T17:00:00Z
@architectural-role Quality Assurance
@description Audits generated binary assets for Spec A5/A10 compliance.
             Validates headers, magic bytes, file sizes, and internal struct alignment.
@core-principles
1. NON-DESTRUCTIVE: Reads files in 'rb' mode only.
2. SPEC AWARE: Contains strict definitions of expected headers and magic values.
3. DETAILED REPORTING: specifics on where and why a file fails validation.
"""

import os
import sys
import struct
import argparse
import theatre_lib as lib

# --- SPECIFICATION CONSTANTS ---
HEADER_SIZE = 32
HEADER_FMT = '<8sHHI' # magic, version, type, width (partial read)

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
    Checks A5 Universal Header validity and file integrity.
    """
    size = os.path.getsize(path)
    if size < HEADER_SIZE:
        print(f"   ❌ [FAIL] {os.path.basename(path)}: Too small ({size} bytes)")
        return False
        
    with open(path, 'rb') as f:
        header_bytes = f.read(HEADER_SIZE)
        
    try:
        # Unpack first 16 bytes to check magic/version
        magic, ver, type_id, width = struct.unpack(HEADER_FMT, header_bytes[:16])
        
        # 1. Magic Check
        if magic not in MAGIC_MAP:
            # Clean up null bytes for printing
            safe_magic = magic.replace(b'\x00', b'.').decode('utf-8', errors='ignore')
            print(f"   ❌ [FAIL] {os.path.basename(path)}: Invalid Magic '{safe_magic}'")
            return False
            
        # 2. Payload Size Check
        # Reads the full 32 bytes to get data_size (last int)
        # Format: 8s H H I I I 12x
        _, _, _, _, _, payload_size = struct.unpack('<8sHHIII12x', header_bytes)
        
        expected_total = HEADER_SIZE + payload_size
        if size != expected_total:
            print(f"   ❌ [FAIL] {os.path.basename(path)}: Size Mismatch. Header says {expected_total}, Disk says {size}")
            return False
            
        # 3. Item Count Heuristics (Optional)
        # e.g., Index file width = count. Payload should be count * 32.
        if magic == b'GSALIDX_':
            if payload_size != width * 32:
                print(f"   ⚠️  [WARN] {os.path.basename(path)}: Index count {width} * 32 != payload {payload_size}")

        print(f"   ✅ [PASS] {os.path.basename(path):<25} | Type: {MAGIC_MAP[magic]:<18} | Items: {width:<6} | Size: {size/1024:.1f} KB")
        return True

    except struct.error:
        print(f"   ❌ [FAIL] {os.path.basename(path)}: Header Malformed")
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
            print(f"   ⚠️  [MISSING] {fname}")

    # 2. Tile Assets (Sample)
    print("\n--- Tile Binaries (Sampling Center) ---")
    # Just check a few tiles to verify the pipeline worked
    sample_tiles = ["7_7", "8_8", "0_0"]
    found_any = False
    
    for tid in sample_tiles:
        tile_dir = os.path.join(base_dir, "tiles", tid)
        if os.path.exists(tile_dir):
            found_any = True
            print(f"   [Tile {tid}]")
            for bin_file in ['buildings.bin', 'building_index.bin', 'rubble.bin', 'heightmap.bin']:
                fpath = os.path.join(tile_dir, bin_file)
                if os.path.exists(fpath):
                    validate_binary(fpath)
    
    if not found_any:
        print("   ⚠️  No sample tiles found. Has baking run?")

    # 3. Bundles
    print("\n--- Asset Bundles ---")
    bundle_dir = os.path.join(base_dir, "bundles")
    if os.path.exists(bundle_dir):
        # recursive walk
        count = 0
        for root, dirs, files in os.walk(bundle_dir):
            for f in files:
                if f.endswith('.pak'):
                    validate_binary(os.path.join(root, f))
                    count += 1
                    if count >= 5: break # Don't spam
            if count >= 5: break
        if count == 0:
            print("   ⚠️  No .pak bundles found.")
    else:
         print("   ⚠️  Bundle directory missing.")

    print("-" * 80)
    print("Audit Complete.\n")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python verify_assets.py <theatre_id>")
        sys.exit(1)
    run_audit(sys.argv[1])