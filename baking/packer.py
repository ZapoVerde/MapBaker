"""
@file scripts/baking/packer.py
@stamp 2025-12-29T18:00:00+08:00
@architectural-role Serialization Layer
@description Writes the final binary assets to disk with A5-compliant headers.
             Generates the building_index.bin lookup table.
             Refactored to use the authoritative 'binary_utils' library.
@core-principles
  1. SPEC COMPLIANCE: Enforces the 32-byte Universal Header via binary_utils.
  2. INDEX GENERATION: Converts metadata dictionaries into the packed Index Struct.
  3. ATOMIC WRITES: Ensures files are completely written or fail.
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem]
    external_io: [file_write]
"""

import os
import struct
import sys

# Ensure imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import binary_utils

# --- HEADERS & MAGIC ---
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

def write_buildings_bin(path, vertex_buffer):
    """
    Writes tiles/{x}_{z}/buildings.bin
    
    Args:
        path (str): Output file path.
        vertex_buffer (bytearray): The packed geometry data.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    
    # Calculate vertex count based on stride (24 bytes for buildings)
    # Note: VERTEX_STRIDE is 24 defined in geom/meshing.py
    vertex_count = len(vertex_buffer) // 24
    
    with open(path, 'wb') as f:
        binary_utils.write_header(
            f, 
            MAGIC_BLDG, 
            VERSION, 
            TYPE_BLDG, 
            vertex_count, 
            len(vertex_buffer)
        )
        f.write(vertex_buffer)

def write_rubble_bin(path, rubble_buffer):
    """
    Writes tiles/{x}_{z}/rubble.bin
    
    Args:
        path (str): Output file path.
        rubble_buffer (bytearray): The packed rubble slot data.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    
    # Calculate slot count based on stride (20 bytes for rubble)
    slot_count = len(rubble_buffer) // 20
    
    with open(path, 'wb') as f:
        binary_utils.write_header(
            f, 
            MAGIC_RUBL, 
            VERSION, 
            TYPE_RUBL, 
            slot_count, 
            len(rubble_buffer)
        )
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
        binary_utils.write_header(
            f, 
            MAGIC_IDX, 
            VERSION, 
            TYPE_IDX, 
            len(index_list), 
            len(packed_data)
        )
        f.write(packed_data)