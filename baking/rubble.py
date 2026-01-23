"""
@file scripts/baking/rubble.py
@stamp 2026-01-23T22:00:00+08:00
@architectural-role Destruction System
@description Generates pre-calculated debris fields for building destruction.
             Uses Rejection Sampling to place debris slots strictly within building
             footprints and packs them into the A5 binary format.
@core-principles
  1. DETERMINISM: Uses building properties to seed the random number generator.
  2. PHYSICALITY: Debris must spawn inside the building walls (Rejection Sampling).
  3. CONFIG DRIVEN: Uses scripts/config.py for density and slot limits.
  4. BINARY PACKING: Outputs the 20-byte GSALRUBL struct.
@api-declaration
  - generate_rubble(index_list: list) -> bytearray
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import struct
import random
import math
import sys
import os
from shapely.geometry import Polygon, Point

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

# --- BINARY SPECS (A5) ---
# Format: off_x(f), off_z(f), rot(f), scale(f), type(B), pad(3x)
# Stride: 20 bytes
RUBBLE_FORMAT = '<ffffB3x'
RUBBLE_STRIDE = 20

def generate_rubble(index_list):
    """
    Generates the rubble manifest for a tile's buildings.
    
    Args:
        index_list (list[dict]): The metadata list produced by geometry.py.
                                 MODIFIES IN-PLACE: Adds 'rubble_start' and 'rubble_count'.
    
    Returns:
        bytearray: The packed binary data for rubble.bin.
    """
    rubble_buffer = bytearray()
    total_slot_count = 0
    
    # Load Config
    cfg = config.DESTRUCTION
    density = cfg['DENSITY_FACTOR']
    min_slots = cfg['MIN_SLOTS']
    max_slots = cfg['MAX_SLOTS']
    max_attempts_mult = cfg['MAX_ATTEMPTS']

    for meta in index_list:
        # 1. Deterministic Seeding
        # Seed with ID + Centroid to ensure repeatable builds
        seed_val = int(meta['id'] + meta['center_x'] + meta['center_z'])
        rng = random.Random(seed_val)
        
        # 2. Calculate Capacity
        area = meta['area']
        target_slots = max(min_slots, min(max_slots, int(area / density)))
        
        # 3. Rejection Sampling
        # Generate random points in bounding box, keep if inside polygon
        poly = Polygon(meta['pts'])
        min_x, min_z, max_x, max_z = meta['bounds']
        
        valid_slots = []
        attempts = 0
        max_tries = target_slots * max_attempts_mult
        
        while len(valid_slots) < target_slots and attempts < max_tries:
            attempts += 1
            
            # Random point in AABB
            rx = rng.uniform(min_x, max_x)
            rz = rng.uniform(min_z, max_z)
            
            if poly.contains(Point(rx, rz)):
                # 4. Generate Attributes
                # Offset relative to building center
                off_x = rx - meta['center_x']
                off_z = rz - meta['center_z']
                
                rotation = rng.uniform(0, 2 * math.pi)
                
                # Gaussian scale: Mean 1.0, SD 0.3, Clamped [0.5, 2.0]
                scale = rng.gauss(1.0, 0.3)
                scale = max(0.5, min(2.0, scale))
                
                debris_type = rng.randint(0, 15)
                
                valid_slots.append((off_x, off_z, rotation, scale, debris_type))

        # 5. Pack Data
        # Record the start index (slot index, not byte offset) for this building
        meta['rubble_start'] = total_slot_count
        meta['rubble_count'] = len(valid_slots)
        
        for slot in valid_slots:
            # pack(fmt, off_x, off_z, rot, scale, type)
            # Padding bytes (3x) are handled automatically by struct
            rubble_buffer.extend(struct.pack(RUBBLE_FORMAT, *slot))
            
        total_slot_count += len(valid_slots)

    return rubble_buffer