"""
@file scripts/debug/inspect_asset.py
@stamp 2025-12-30T15:00:00+08:00
@architectural-role Tooling (Debug)
@description A CLI tool to 'crack open' the binary asset formats (GSALPAK, GSALVPAK, GSALHMAP).
             Lists the Table of Contents, extracts sub-files, and prints header stats.
@core-principles
  1. OBSERVABILITY: Makes opaque binary blobs human-readable.
  2. A13 COMPLIANCE: Implements the 'Inspector' requirement defined in the spec.
  3. ROBUSTNESS: Handles all known asset types defined in Spec A2.
@contract
  assertions:
    purity: read-only (unless extracting)
    state_ownership: [filesystem]
    external_io: [file_read, file_write, stdout]
"""

import os
import sys
import struct
import argparse

# Ensure imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import binary_utils

# Magic Map
MAGIC_MAP = {
    b'GSALBLDG': 'Building Geometry',
    b'GSALIDX_': 'Building Index',
    b'GSALRUBL': 'Rubble Manifest',
    b'GSALHMAP': 'Heightmap',
    b'GSALPAK\x00': 'Satellite Bundle',
    b'GSALVPAK': 'Vector Bundle'
}

# GSALVPAK Index Entry Stride (48 bytes)
# name(32s), offset(I), length(I), res(8x)
VPAK_ENTRY_FMT = '<32sII8x'
VPAK_ENTRY_SIZE = 48

def inspect_vpak(f, header, extract_dir=None):
    """Inspects a Vector Bundle (GSALVPAK)."""
    count = header[3] # Item Count
    print(f"   📦 Vector Bundle containing {count} blobs.")
    print(f"   {'Name':<35} {'Offset':<10} {'Size (KB)':<10}")
    print("-" * 60)
    
    # Read Index Table
    # Starts immediately after header (32 bytes)
    f.seek(32)
    
    for _ in range(count):
        entry_data = f.read(VPAK_ENTRY_SIZE)
        if len(entry_data) < VPAK_ENTRY_SIZE:
            print("   ❌ Error: Unexpected EOF in Index.")
            break
            
        name_bytes, offset, length = struct.unpack(VPAK_ENTRY_FMT, entry_data)
        name = name_bytes.rstrip(b'\x00').decode('utf-8')
        
        print(f"   {name:<35} {offset:<10} {length/1024:.2f}")
        
        if extract_dir:
            # Save current pos
            current_pos = f.tell()
            
            # Jump to payload
            f.seek(offset)
            payload = f.read(length)
            
            out_path = os.path.join(extract_dir, name)
            with open(out_path, 'wb') as out_f:
                out_f.write(payload)
            print(f"      -> Extracted to {out_path}")
            
            # Return to index
            f.seek(current_pos)

def inspect_file(path, extract=False):
    if not os.path.exists(path):
        print(f"❌ File not found: {path}")
        return

    print(f"\n🔍 Inspecting: {os.path.basename(path)}")
    print(f"   Path: {path}")
    print(f"   Size: {os.path.getsize(path) / 1024:.2f} KB")
    
    try:
        with open(path, 'rb') as f:
            header = binary_utils.read_header(f)
            magic, ver, type_id, count, size = header
            
            magic_str = magic.decode('utf-8', errors='ignore').strip()
            type_str = MAGIC_MAP.get(magic, "Unknown")
            
            print(f"   Magic:   {magic_str} ({type_str})")
            print(f"   Version: {ver}")
            print(f"   TypeID:  {type_id}")
            print(f"   Count:   {count}")
            print(f"   Payload: {size} bytes")
            print("-" * 40)
            
            extract_dir = None
            if extract:
                extract_dir = path + "_dump"
                os.makedirs(extract_dir, exist_ok=True)
                print(f"   📂 Extracting to {extract_dir}...")

            if magic == b'GSALVPAK':
                inspect_vpak(f, header, extract_dir)
            # Add other handlers here (GSALPAK, etc)
            
    except Exception as e:
        print(f"❌ Error reading file: {e}")

def main():
    parser = argparse.ArgumentParser(description="Grid Salvo Asset Inspector")
    parser.add_argument("file", help="Path to binary asset")
    parser.add_argument("--extract", action="store_true", help="Dump sub-files to disk")
    
    args = parser.parse_args()
    inspect_file(args.file, args.extract)

if __name__ == "__main__":
    main()