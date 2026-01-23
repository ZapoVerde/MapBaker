"""
@file scripts/baking/validator.py
@stamp 2025-12-29T16:00:00+08:00
@architectural-role Quality Assurance (Validation Gates)
@description Implements the mandatory A13 Validation Gates.
             Gate 1: Verifies Projection Math integrity (Drift Check).
             Gate 2: Verifies Binary Asset integrity (Header Check).
@core-principles
  1. FAIL FAST: If math is drifting, abort the entire pipeline immediately.
  2. TRUST BUT VERIFY: Read back every binary header generated to ensure spec compliance.
  3. ZERO TOLERANCE: Math drift tolerance is < 1cm (0.01m).
@contract
  assertions:
    purity: pure (math check), stateful (file check)
    state_ownership: [filesystem]
    external_io: [file_read]
"""

import os
import struct
import math
import sys

# Ensure imports work from scripts root
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import binary_utils

def validate_projection_math(origin_lat, origin_lon):
    """
    Gate 1: Performs a sanity check on the projection math to ensure
    the environment's math libraries haven't drifted from the Spec A11 definition.
    
    Args:
        origin_lat (float): Theatre Origin Latitude.
        origin_lon (float): Theatre Origin Longitude.
        
    Raises:
        RuntimeError: If drift is detected > 0.01m.
    """
    print("[Gate 1] 📐 Validating Projection Math...")
    
    # 1. Origin Check (Must be 0,0)
    x, z = lib.project_to_game(origin_lat, origin_lon, origin_lat, origin_lon)
    if abs(x) > 0.001 or abs(z) > 0.001:
        raise RuntimeError(f"Math Drift: Origin projected to ({x}, {z}) instead of (0,0)")

    # 2. North Check (1 Degree North)
    # Validate that the projection logic is internally consistent with Mercator formula
    target_lat = origin_lat + 1.0
    
    # Calculate Expected manually using raw formulas
    # My = ln(tan((90+lat)*pi/360)) * R
    # GameZ = -(My_target - My_origin) * cos(origin_lat)
    
    R = 6378137.0
    shift = 2.0 * math.pi * R / 2.0
    
    def raw_my(lat):
        mx = 0
        lat = max(min(lat, 85.05112878), -85.05112878)
        my = math.log(math.tan((90 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
        return my * shift / 180.0
        
    o_my = raw_my(origin_lat)
    t_my = raw_my(target_lat)
    cos_lat = math.cos(math.radians(origin_lat))
    
    expected_z = -(t_my - o_my) * cos_lat
    
    # Run Library Projection
    lx, lz = lib.project_to_game(target_lat, origin_lon, origin_lat, origin_lon)
    
    delta = abs(lz - expected_z)
    if delta > 0.01:
         raise RuntimeError(f"Math Drift: North projection delta {delta}m exceeds 1cm tolerance.")
         
    print("   ✅ Projection Integrity Verified.")

def validate_binary_header(path, expected_magic):
    """
    Gate 2: Verifies that a generated binary file matches the Spec A2 Universal Header.
    
    Args:
        path (str): Path to the binary file.
        expected_magic (bytes): The expected 8-byte magic (e.g. b'GSALHMAP').
        
    Returns:
        bool: True if valid.
    """
    if not os.path.exists(path):
        print(f"   ❌ Validation Failed: File not found {path}")
        return False
        
    try:
        with open(path, 'rb') as f:
            magic, ver, type_id, count, size = binary_utils.read_header(f)
            
            # Check 1: Magic
            if magic != expected_magic:
                print(f"   ❌ Header Mismatch: Expected {expected_magic}, got {magic}")
                return False
                
            # Check 2: Size
            # Total size should be Header (32) + Payload
            file_size = os.path.getsize(path)
            expected_total = 32 + size
            
            if file_size != expected_total:
                print(f"   ❌ Size Mismatch: Header says {expected_total}, Disk says {file_size}")
                return False
                
            return True
            
    except Exception as e:
        print(f"   ❌ Validation Exception: {e}")
        return False