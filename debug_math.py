"""
@file scripts/debug_math.py
@stamp 2025-12-29T13:32:00+08:00
@architectural-role Utility (Debug)
@description Diagnostic tool to trace the 'Golden Coordinate' math failure by comparing
             the implemented algorithm against the manual test expectation steps.
@core-principles
  1. IS a temporary diagnostic tool.
  2. MUST output raw math steps to console for human verification.
  3. IS NOT part of the production pipeline.
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: [stdout]

python scripts/debug_math.py
"""

import math

# --- CONSTANTS ---
EARTH_RADIUS = 6378137.0
ORIGIN_SHIFT = 2.0 * math.pi * EARTH_RADIUS / 2.0

ORIGIN_LAT = 48.50
TARGET_LAT = 48.75

def library_mercator_y(lat):
    """The implementation currently in theatre_lib.py"""
    # math.tan input must be radians. 
    # (90 + lat) * pi / 360  === (pi/4) + (lat_rad/2)
    # This is the correct standard formula for Mercator projection.
    my = math.log(math.tan((90 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
    my = my * ORIGIN_SHIFT / 180.0
    return my

def manual_mercator_y(lat):
    """The formula described in the Test comments"""
    # My = ln(tan((90+lat)*pi/360)) * EARTH_RADIUS
    # Note: The test comment said * 6378137 (Earth Radius), 
    # whereas the library logic effectively does * ORIGIN_SHIFT / 180 ... which is different?
    
    # ORIGIN_SHIFT = PI * R
    # Lib formula: val * (PI * R) / 180 / (PI / 180)
    #            = val * (PI * R) / 180 * (180 / PI)
    #            = val * R
    # They should be identical if the math simplifies correctly.
    
    val = math.log(math.tan((90 + lat) * math.pi / 360.0))
    return val * EARTH_RADIUS

def main():
    print(f"--- CONSTANTS ---")
    print(f"EARTH_RADIUS: {EARTH_RADIUS}")
    print(f"ORIGIN_SHIFT: {ORIGIN_SHIFT}")
    print(f"Scale Factor (Cos 48.5): {math.cos(math.radians(ORIGIN_LAT))}")
    
    print(f"\n--- ORIGIN (48.50) ---")
    lib_o = library_mercator_y(ORIGIN_LAT)
    man_o = manual_mercator_y(ORIGIN_LAT)
    print(f"Lib My: {lib_o}")
    print(f"Man My: {man_o}")
    print(f"Diff:   {lib_o - man_o}")
    
    print(f"\n--- TARGET (48.75) ---")
    lib_t = library_mercator_y(TARGET_LAT)
    man_t = manual_mercator_y(TARGET_LAT)
    print(f"Lib My: {lib_t}")
    print(f"Man My: {man_t}")
    print(f"Diff:   {lib_t - man_t}")
    
    print(f"\n--- DELTA (Target - Origin) ---")
    d_lib = lib_t - lib_o
    d_man = man_t - man_o
    print(f"Lib Delta: {d_lib}")
    print(f"Man Delta: {d_man}")
    
    print(f"\n--- GAME Z (Delta * Scale) ---")
    scale = math.cos(math.radians(ORIGIN_LAT))
    z_lib = d_lib * scale
    z_man = d_man * scale
    
    print(f"Lib Z: {z_lib}")
    print(f"Man Z: {z_man}")
    
    print(f"\n--- EXPECTATION CHECK ---")
    expected = 28107.76 # From test
    print(f"Test Expects: {expected}")
    print(f"Lib Error: {abs(z_lib - expected)}")
    print(f"Man Error: {abs(z_man - expected)}")

if __name__ == "__main__":
    main()