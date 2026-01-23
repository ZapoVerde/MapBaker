"""
@file scripts/baking/bundler.py
@stamp 2025-12-29T18:10:00+08:00
@architectural-role Asset Bundler
@description Implements the A10 Storage Specification. Packs loose tile assets
             into optimized binary bundles.
             Refactored to use 'binary_utils' and the 32-byte Universal Header (A2),
             replacing the legacy 64-byte header format.
@core-principles
  1. COST OPTIMIZATION: Reduces file count by ~93% to save API costs.
  2. UNIVERSAL COMPLIANCE: Uses binary_utils for header generation (A2).
  3. SPATIAL LOCALITY: Groups assets commonly accessed together.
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
PAK_MAGIC = b'GSALPAK\x00' # Satellite
VPAK_MAGIC = b'GSALVPAK'  # Vector

# Type IDs (arbitrary unique IDs for the engine)
TYPE_PAK = 10
TYPE_VPAK = 11

VERSION = 1

# Index Formats
# 1. GSALPAK Index Entry (Satellite Grid)
# lx(B), ly(B), res(H), offset(I), length(I) = 12 bytes
PAK_INDEX_FMT = '<BBHII'
PAK_INDEX_STRIDE = 12

# 2. GSALVPAK Blob Entry (Named Vector Blobs)
# name(32s), offset(I), length(I), res(8x) = 48 bytes
VPAK_BLOB_FMT = '<32sII8x'
VPAK_BLOB_STRIDE = 48

def pack_vector_bundle(tile_dir, output_path):
    """
    Packs buildings.bin, rubble.bin, and building_index.bin into a single .pak file.
    Uses A2 Universal Header.
    
    Args:
        tile_dir (str): Directory containing the loose .bin files.
        output_path (str): Destination path for the .pak bundle.
    """
    files_to_pack = ['buildings.bin', 'building_index.bin', 'rubble.bin']
    blobs = []
    
    # 1. Read Blobs
    for fname in files_to_pack:
        fpath = os.path.join(tile_dir, fname)
        if os.path.exists(fpath):
            with open(fpath, 'rb') as f:
                data = f.read()
                blobs.append({
                    'name': fname.encode('utf-8'),
                    'data': data
                })
    
    if not blobs:
        return False
        
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # 2. Calculate Sizes
    count = len(blobs)
    index_size = count * VPAK_BLOB_STRIDE
    data_size = sum(len(b['data']) for b in blobs)
    total_payload_size = index_size + data_size
    
    with open(output_path, 'wb') as f:
        # 3. Write Universal Header (32 bytes)
        binary_utils.write_header(
            f,
            VPAK_MAGIC,
            VERSION,
            TYPE_VPAK,
            count,
            total_payload_size
        )
        
        # 4. Write Index
        # Offsets are relative to the START of the file (Header + Index + Data)
        # Header is 32 bytes.
        current_offset = 32 + index_size
        
        for blob in blobs:
            f.write(struct.pack(
                VPAK_BLOB_FMT,
                blob['name'],
                current_offset,
                len(blob['data'])
            ))
            current_offset += len(blob['data'])
            
        # 5. Write Payloads
        for blob in blobs:
            f.write(blob['data'])
            
    return True

def pack_satellite_bundle(base_dir, zoom, bx, by, output_path):
    """
    Packs 16 Z-level tiles (4x4 grid) into a single bundle.
    Formula: Parent bundle (BX, BY) contains children (BX*4 + x, BY*4 + y)
    Uses A2 Universal Header.
    """
    tiles = []
    
    # Iterate 4x4 subgrid
    for ly in range(4):
        for lx in range(4):
            tx = bx * 4 + lx
            ty = by * 4 + ly
            
            # Construct path (standard XYZ layout)
            tile_path = os.path.join(base_dir, str(tx), f"{ty}.jpg") # Assuming jpg/png source
            
            if os.path.exists(tile_path):
                with open(tile_path, 'rb') as f:
                    tiles.append({
                        'lx': lx,
                        'ly': ly,
                        'data': f.read()
                    })
    
    if not tiles:
        return False
        
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Header (32)
    # Index: We stick to 16 slots fixed for the grid, or dynamic?
    # Spec A10 originally said 16 slots. A2 Header 'Count' implies active items.
    # Let's write 16 slots to map the 4x4 grid deterministically.
    slot_count = 16
    index_size = slot_count * PAK_INDEX_STRIDE
    
    # Calculate payload size (Index + Data)
    data_size = sum(len(t['data']) for t in tiles)
    total_payload_size = index_size + data_size
    
    with open(output_path, 'wb') as f:
        # Write Header
        binary_utils.write_header(
            f,
            PAK_MAGIC,
            VERSION,
            TYPE_PAK,
            slot_count,
            total_payload_size
        )
        
        # Calculate offsets
        current_offset = 32 + index_size
        tile_map = {(t['lx'], t['ly']): t for t in tiles}
        
        # Write 16 Index Entries (Row Major)
        for ly in range(4):
            for lx in range(4):
                if (lx, ly) in tile_map:
                    blob = tile_map[(lx, ly)]
                    length = len(blob['data'])
                    f.write(struct.pack(PAK_INDEX_FMT, lx, ly, 0, current_offset, length))
                    current_offset += length
                else:
                    # Empty slot
                    f.write(struct.pack(PAK_INDEX_FMT, lx, ly, 0, 0, 0))
        
        # Write Data (only for existing tiles)
        for ly in range(4):
            for lx in range(4):
                if (lx, ly) in tile_map:
                    f.write(tile_map[(lx, ly)]['data'])
                    
    return True