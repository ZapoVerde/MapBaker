"""
@file scripts/baking/bundler.py
@stamp 2026-01-23T18:40:00+08:00
@architectural-role Asset Bundler
@description Implements the A10 Storage Specification. Packs Visuals, Physics, and Vectors
             into optimized 'Composite Bundles' (.pak) for streaming.
             Updated to support the multi-payload GSALPAK format.
@core-principles
  1. COMPOSITE CONTAINER: One file per sector containing all data types (Vis, Phys, Vec).
  2. UNIVERSAL COMPLIANCE: Uses binary_utils for header generation (A2).
  3. NESTED BLOBS: The 'Vectors' payload is itself a mini-container (VPAK) of buildings/rubble.
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem]
    external_io: [file_read, file_write]
"""

import os
import struct
import sys

# Ensure imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import binary_utils

# --- CONSTANTS ---

# Magic Bytes
PAK_MAGIC = b'GSALPAK\x00' # Composite Bundle
VPAK_MAGIC = b'GSALVPAK'  # Internal Vector Blob

# Composite Entry Types (A10 Spec)
TYPE_VIS_16 = 0  # WebP Texture (Parent)
TYPE_HGT_16 = 2  # Uint16 Heightmap
TYPE_VEC_BIN = 3 # Vector Blob (Nested VPAK)

VERSION = 1

# GSALPAK Index Entry (32 bytes)
# type(B), lx(B), ly(B), res(B), offset(I), length(I), pad(20x)
PAK_INDEX_FMT = '<BBBBI12x' # Adjusted padding to match 32 bytes (1+1+1+1 + 4+4 + 20 = 32)
# Wait, A10 Spec says: 
# Offset 0: Type (1)
# Offset 1: LocalX (1)
# Offset 2: LocalY (1)
# Offset 3: Reserved (1)
# Offset 4: Offset (4)
# Offset 8: Length (4)
# Offset 12: Padding (20)
# Total: 32 bytes.
# Struct format: B B B B I I 20x 
PAK_INDEX_FMT = '<BBBBI I 20x'

# GSALVPAK Index Entry (48 bytes) - For the internal vector blob
# name(32s), offset(I), length(I), res(8x)
VPAK_BLOB_FMT = '<32sII8x'
VPAK_BLOB_STRIDE = 48

def _create_vector_payload(tile_dir):
    """
    Internal helper. Aggregates buildings.bin, rubble.bin, etc. into a single VPAK byte blob.
    Returns bytes or None if empty.
    """
    files_to_pack = ['buildings.bin', 'building_index.bin', 'rubble.bin']
    blobs = []
    
    # 1. Read Files
    for fname in files_to_pack:
        fpath = os.path.join(tile_dir, fname)
        if os.path.exists(fpath):
            with open(fpath, 'rb') as f:
                data = f.read()
                # Only pack if data exists
                if len(data) > 0:
                    blobs.append({
                        'name': fname.encode('utf-8'),
                        'data': data
                    })
    
    if not blobs:
        return None
        
    # 2. Construct VPAK in memory
    count = len(blobs)
    index_size = count * VPAK_BLOB_STRIDE
    data_size = sum(len(b['data']) for b in blobs)
    total_size = index_size + data_size
    
    # Header is 32 bytes
    header = struct.pack(
        binary_utils.HEADER_FORMAT,
        VPAK_MAGIC,
        VERSION,
        11, # Type ID for VPAK
        count,
        total_size
    )
    
    buffer = bytearray()
    buffer.extend(header)
    
    current_offset = 32 + index_size
    
    # Write Index
    for blob in blobs:
        buffer.extend(struct.pack(
            VPAK_BLOB_FMT,
            blob['name'],
            current_offset,
            len(blob['data'])
        ))
        current_offset += len(blob['data'])
        
    # Write Data
    for blob in blobs:
        buffer.extend(blob['data'])
        
    return bytes(buffer)

def pack_composite_bundle(tile_dir, visual_path, height_path, output_path):
    """
    Generates the final GSALPAK Composite Bundle.
    
    Args:
        tile_dir (str): Directory containing vector bins.
        visual_path (str): Path to the generated WebP image.
        height_path (str): Path to the Z16 Uint16 heightmap.
        output_path (str): Final destination .pak file.
    """
    entries = []
    
    # 1. Prepare Visuals (Type 0)
    if visual_path and os.path.exists(visual_path):
        with open(visual_path, 'rb') as f:
            data = f.read()
            entries.append({
                'type': TYPE_VIS_16,
                'lx': 0, 'ly': 0,
                'data': data
            })
            
    # 2. Prepare Physics (Type 2)
    if height_path and os.path.exists(height_path):
        with open(height_path, 'rb') as f:
            data = f.read()
            entries.append({
                'type': TYPE_HGT_16,
                'lx': 0, 'ly': 0,
                'data': data
            })
            
    # 3. Prepare Vectors (Type 3)
    vec_data = _create_vector_payload(tile_dir)
    if vec_data:
        entries.append({
            'type': TYPE_VEC_BIN,
            'lx': 0, 'ly': 0,
            'data': vec_data
        })
        
    if not entries:
        return False
        
    # 4. Serialize Composite Bundle
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    count = len(entries)
    # Index Entry Size is 32 bytes
    index_size = count * 32 
    payload_size = sum(len(e['data']) for e in entries)
    
    with open(output_path, 'wb') as f:
        # Write Universal Header (32 bytes)
        # Type ID 10 = Composite Bundle
        binary_utils.write_header(
            f,
            PAK_MAGIC,
            VERSION,
            10, 
            count,
            index_size + payload_size
        )
        
        current_offset = 32 + index_size
        
        # Write Index
        for e in entries:
            length = len(e['data'])
            # fmt: <BBBBI I 20x
            f.write(struct.pack(
                PAK_INDEX_FMT,
                e['type'],
                e['lx'],
                e['ly'],
                0, # Reserved
                current_offset,
                length
            ))
            current_offset += length
            
        # Write Payloads
        for e in entries:
            f.write(e['data'])
            
    return True