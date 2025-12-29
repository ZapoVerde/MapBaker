"""
@file scripts/baking/bundler.py
@stamp 2025-12-25T16:00:00Z
@architectural-role Asset Bundler
@description Implements the A10 Storage Specification. Packs loose tile assets
             into optimized binary bundles to minimize R2 Class A operations.
             Handles 'GSALPAK' (Satellite Grid) and 'GSALVPAK' (Named Blobs).
@core-principles
1. COST OPTIMIZATION: Reduces file count by ~93% to save API costs.
2. SPATIAL LOCALITY: Groups assets commonly accessed together (e.g. vector layers).
3. HEADER ALIGNMENT: Ensures headers are padded and aligned for efficient reading.
"""

import os
import struct

# --- CONSTANTS ---

# 1. GSALPAK (Satellite Grid Bundle)
# Header: magic(8s), ver(H), tile_count(H), res(I) = 16 bytes
PAK_HEADER_FMT = '<8sHHI'
PAK_MAGIC = b'GSALPAK\x00'
PAK_VERSION = 1
# Index Entry: lx(B), ly(B), res(H), offset(I), length(I) = 12 bytes
PAK_INDEX_FMT = '<BBHII'

# 2. GSALVPAK (Vector Blob Bundle)
# Header: magic(8s), ver(H), blob_count(H), res(I) = 16 bytes
VPAK_HEADER_FMT = '<8sHHI'
VPAK_MAGIC = b'GSALVPAK'
VPAK_VERSION = 1
# Blob Entry: name(32s), offset(I), length(I), res(8x) = 48 bytes
VPAK_BLOB_FMT = '<32sII8x'

def pack_vector_bundle(tile_dir, output_path):
    """
    Packs buildings.bin, rubble.bin, and building_index.bin into a single .pak file.
    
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
    
    # 2. Calculate Offsets
    # Header (16) + Index Entries (48 * N)
    data_offset = 16 + (48 * len(blobs))
    
    with open(output_path, 'wb') as f:
        # 3. Write Header
        f.write(struct.pack(VPAK_HEADER_FMT, VPAK_MAGIC, VPAK_VERSION, len(blobs), 0))
        
        # 4. Write Index
        current_offset = data_offset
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
    
    Args:
        base_dir (str): Root of the tile tree (e.g. .../tiles/satellite/17)
        zoom (int): The source zoom level (e.g. 17).
        bx (int): Bundle X coordinate.
        by (int): Bundle Y coordinate.
        output_path (str): Destination.
    """
    tiles = []
    
    # Iterate 4x4 subgrid
    for ly in range(4):
        for lx in range(4):
            tx = bx * 4 + lx
            ty = by * 4 + ly
            
            # Construct path (standard XYZ layout)
            tile_path = os.path.join(base_dir, str(tx), f"{ty}.jpg")
            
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
    
    # Header (16) + Index (16 entries * 12 bytes = 192) = 208 bytes
    # We pre-allocate slots for all 16 potential tiles, even if missing
    data_offset = 208
    
    with open(output_path, 'wb') as f:
        # Write Header (Fixed tile_count of 16 for alignment simplicity in shader/worker)
        f.write(struct.pack(PAK_HEADER_FMT, PAK_MAGIC, PAK_VERSION, 16, 0))
        
        # Calculate offsets first
        current_offset = data_offset
        tile_map = {(t['lx'], t['ly']): t for t in tiles}
        
        # Write 16 Index Entries (Row Major: 0,0 -> 1,0 ...)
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
        
        # Write Data
        for ly in range(4):
            for lx in range(4):
                if (lx, ly) in tile_map:
                    f.write(tile_map[(lx, ly)]['data'])
                    
    return True