"""
@file scripts/verify_assets.py
@stamp 2026-01-25T01:30:00Z
@architectural-role Quality Assurance (Local)
@description Audits generated binary assets for Spec A5/A10 compliance.
             Updated to match binary_utils null-stripping behavior for magic bytes.
@core-principles
  1. SINGLE TRUTH: Uses binary_utils for authoritative header parsing.
  2. NON-DESTRUCTIVE: Read-only access to local filesystem.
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
# Keys are stripped of trailing nulls to match binary_utils.read_header()
MAGIC_MAP = {
    b'GSALBLDG': 'Building Geometry',
    b'GSALIDX_': 'Building Index',
    b'GSALRUBL': 'Rubble Manifest',
    b'GSALHMAP': 'Heightmap',
    b'GSALPAK':  'Satellite Bundle',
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
            # read_header returns magic with nulls stripped
            magic, ver, type_id, count, payload_size = binary_utils.read_header(f)
        
        # 1. Magic Check
        if magic not in MAGIC_MAP:
            clean_magic = magic.decode('utf-8', errors='ignore')
            print(f"   ❌ [FAIL] {os.path.basename(path)}: Invalid Magic '{clean_magic}'")
            return False
            
        # 2. Payload Size Check
        # Total File Size = Header Size (32) + Payload Size
        expected_total = 32 + payload_size
        
        if size != expected_total:
            print(f"   ❌ [FAIL] {os.path.basename(path)}: Size Mismatch. Header says {expected_total}, Disk says {size}")
            return False
            
        # 3. Item Count Heuristics for Index files
        if magic == b'GSALIDX_':
            # Index Entry is 32 bytes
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
    try:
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
    except Exception as e:
        print(f"   ❌ [FAIL] {os.path.basename(path)}: Error {e}")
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
    
    for fname, validator_fn in files.items():
        fpath = os.path.join(base_dir, fname)
        if os.path.exists(fpath):
            validator_fn(fpath)
        else:
            # Skip if file hasn't been generated yet
            pass 

    # 2. Tile Assets (Sample)
    print("\n--- Bundles (Sampling) ---")
    bundle_dir = os.path.join(base_dir, "bundles", "composite", "16")
    
    if os.path.exists(bundle_dir):
        paks = [f for f in os.listdir(bundle_dir) if f.endswith('.pak')]
        if not paks:
            print("   ⚠️  No bundles found.")
        else:
            count = 0
            for f in paks:
                validate_binary(os.path.join(bundle_dir, f))
                count += 1
                if count >= 5: break
    else:
         print("   ⚠️  Bundle directory missing.")

    print("-" * 80)
    print("Audit Complete.\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Grid Salvo Asset Auditor")
    parser.add_argument("theatre_id", help="Theatre ID")
    args = parser.parse_args()
    
    run_audit(args.theatre_id)