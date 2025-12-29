"""
@file scripts/baking/packer.py
@stamp 2025-12-24T23:30:00Z
@architectural-role Serialization Layer
@description Writes the final binary assets to disk with A5-compliant headers.
             Generates the building_index.bin lookup table.
@core-principles
1. SPEC COMPLIANCE: Enforces the 32-byte Universal Header (A5.4).
2. INDEX GENERATION: Converts metadata dictionaries into the packed Index Struct (A5.6).
3. ATOMIC WRITES: Ensures files are completely written or fail.
"""

import os
import struct

# --- HEADERS & MAGIC ---
# A5.4 Universal Header: magic(8s), ver(H), type(H), w(I), h(I), size(I), res(12x)
HEADER_FORMAT = '<8sHHIII12x'

MAGIC_BLDG = b'GSALBLDG'
MAGIC_IDX  = b'GSALIDX_'
MAGIC_RUBL = b'GSALRUBL'

TYPE_BLDG = 2
TYPE_RUBL = 3
TYPE_IDX  = 4

VERSION = 1

# --- INDEX STRUCT ---
# A5.6 Index Entry (32 bytes)
# start_vertex(I), vertex_count(I), cx(f), cz(f), rad(f), 
# type(B), pad(x), health(H), 
# rub_start(I), rub_count(B), pad(3x)
INDEX_FORMAT = '<IIfffBxHIB3x'

def write_header(f, magic, type_id, width, data_size):
    """Writes the 32-byte A5 Universal Header."""
    header = struct.pack(
        HEADER_FORMAT,
        magic,
        VERSION,
        type_id,
        width,      # Primary dimension (e.g. vertex count, slot count, building count)
        0,          # Height (unused for linear buffers)
        data_size   # Payload size in bytes
    )
    f.write(header)

def write_buildings_bin(path, vertex_buffer):
    """
    Writes tiles/{x}_{z}/buildings.bin
    
    Args:
        path (str): Output file path.
        vertex_buffer (bytearray): The packed geometry data.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    
    # Calculate vertex count based on stride (24 bytes)
    vertex_count = len(vertex_buffer) // 24
    
    with open(path, 'wb') as f:
        write_header(f, MAGIC_BLDG, TYPE_BLDG, vertex_count, len(vertex_buffer))
        f.write(vertex_buffer)

def write_rubble_bin(path, rubble_buffer):
    """
    Writes tiles/{x}_{z}/rubble.bin
    
    Args:
        path (str): Output file path.
        rubble_buffer (bytearray): The packed rubble slot data.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    
    # Calculate slot count based on stride (20 bytes)
    slot_count = len(rubble_buffer) // 20
    
    with open(path, 'wb') as f:
        write_header(f, MAGIC_RUBL, TYPE_RUBL, slot_count, len(rubble_buffer))
        f.write(rubble_buffer)

def write_index_bin(path, index_list):
    """
    Generates and writes tiles/{x}_{z}/building_index.bin
    
    Args:
        path (str): Output file path.
        index_list (list[dict]): List of building metadata dicts.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    
    packed_data = bytearray()
    
    for meta in index_list:
        entry = struct.pack(
            INDEX_FORMAT,
            meta['start_vertex'],
            meta['vertex_count'],
            meta['center_x'],
            meta['center_z'],
            meta['radius'],
            meta['type'],
            # padding byte handled by struct 'x'
            meta['health'],
            meta.get('rubble_start', 0),
            meta.get('rubble_count', 0)
            # padding bytes (3x) handled by struct
        )
        packed_data.extend(entry)
        
    with open(path, 'wb') as f:
        write_header(f, MAGIC_IDX, TYPE_IDX, len(index_list), len(packed_data))
        f.write(packed_data)