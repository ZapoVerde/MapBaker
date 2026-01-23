"""
@file scripts/compare_projections.py
@stamp 2025-12-30T14:10:00Z
@architectural-role Utility
@description CLI utility that compares two JSON coordinate manifests (Python vs TypeScript) 
             and strictly enforces the 1cm drift tolerance.
@core-principles
  1. IS the automated judge for Cross-Language Parity (A13 Gate 1).
  2. MUST exit with a non-zero status code if any point deviates > 0.01m.
  3. PROVIDES detailed error reporting for drift diagnosis.
@api-declaration
  - compare_files(ref_path: str, target_path: str) -> bool
  - main() -> None
@contract
  assertions:
    purity: read-only
    state_ownership: none
    external_io: [file_read, stdout]
"""

import json
import argparse
import sys
import math
import os

# Tolerance in meters (1cm)
DRIFT_TOLERANCE = 0.01

def compare_files(ref_path, target_path):
    """
    Compares two JSON coordinate files for mathematical parity.
    
    Args:
        ref_path (str): Path to the reference JSON (usually Python output).
        target_path (str): Path to the target JSON (usually TypeScript output).
        
    Returns:
        bool: True if pass, False if fail.
    """
    if not os.path.exists(ref_path):
        print(f"❌ Reference file not found: {ref_path}")
        return False
    if not os.path.exists(target_path):
        print(f"❌ Target file not found: {target_path}")
        return False

    try:
        with open(ref_path, 'r') as f:
            ref_data = json.load(f)
        with open(target_path, 'r') as f:
            target_data = json.load(f)
    except json.JSONDecodeError as e:
        print(f"❌ JSON Decode Error: {e}")
        return False

    if len(ref_data) != len(target_data):
        print(f"❌ Count Mismatch: Reference has {len(ref_data)}, Target has {len(target_data)}")
        return False

    failures = 0
    
    print(f"🔍 Comparing {len(ref_data)} points...")
    print(f"   Tolerance: {DRIFT_TOLERANCE}m")

    # Assuming ordered lists for simplicity. 
    # Production version might map by lat/lon key if order varies.
    for i, (ref, tgt) in enumerate(zip(ref_data, target_data)):
        
        # Verify inputs match
        lat_diff = abs(ref['lat'] - tgt['lat'])
        lon_diff = abs(ref['lon'] - tgt['lon'])
        
        if lat_diff > 0.000001 or lon_diff > 0.000001:
            print(f"   ⚠️  Point {i}: Input Lat/Lon mismatch! Comparison invalid.")
            failures += 1
            continue

        # Check Deltas
        dx = abs(ref['x'] - tgt['x'])
        dz = abs(ref['z'] - tgt['z'])
        
        if dx > DRIFT_TOLERANCE or dz > DRIFT_TOLERANCE:
            print(f"   ❌ Point {i} [Lat:{ref['lat']:.4f}, Lon:{ref['lon']:.4f}] FAILED")
            print(f"      Ref: ({ref['x']:.4f}, {ref['z']:.4f})")
            print(f"      Tgt: ({tgt['x']:.4f}, {tgt['z']:.4f})")
            print(f"      Delta: X={dx:.5f}m, Z={dz:.5f}m")
            failures += 1

    if failures == 0:
        print("✅ Parity Verified. No drift detected.")
        return True
    else:
        print(f"🛑 Verification FAILED. {failures} points drifted beyond tolerance.")
        return False

def main():
    parser = argparse.ArgumentParser(description="Compare Projection Parity")
    parser.add_argument("reference", help="Path to Reference JSON (Python)")
    parser.add_argument("target", help="Path to Target JSON (TypeScript)")
    
    args = parser.parse_args()
    
    success = compare_files(args.reference, args.target)
    
    if not success:
        sys.exit(1)

if __name__ == "__main__":
    main()