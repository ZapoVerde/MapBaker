"""
@file scripts/project_points.py
@stamp 2025-12-30T14:05:00Z
@architectural-role Utility
@description CLI utility that reads a JSON list of Lat/Lon coordinates and projects 
             them into Game Space (X, Z) using the authoritative 'theatre_lib'.
             Used to generate the 'Reference Truth' for Cross-Language Parity checks.
@core-principles
  1. IS a standalone CLI tool for coordinate validation.
  2. MUST use the authoritative 'theatre_lib' for all math operations.
  3. ENFORCES the A13 Gate 1 requirement for cross-language parity.
@api-declaration
  - process_points(input_path: str, output_path: str, origin_lat: float, origin_lon: float) -> None
  - generate_test_points(count: int, origin_lat: float, origin_lon: float) -> list[dict]
  - main() -> None
@contract
  assertions:
    purity: read-only
    state_ownership: none
    external_io: file_write
"""

import json
import argparse
import sys
import os

# Ensure local libs are importable
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import theatre_lib as lib

def process_points(input_path, output_path, origin_lat, origin_lon):
    """
    Reads Lat/Lon points, projects them, and writes the result.
    """
    if not os.path.exists(input_path):
        print(f"❌ Input file not found: {input_path}")
        sys.exit(1)

    with open(input_path, 'r') as f:
        data = json.load(f)

    # Input format expected: [ {"lat": 48.5, "lon": -122.2}, ... ]
    # Output format: [ {"x": 0.0, "z": 0.0, "lat": 48.5, "lon": -122.2}, ... ]
    
    results = []
    
    print(f"📐 Projecting {len(data)} points...")
    print(f"   Origin: {origin_lat}, {origin_lon}")

    for pt in data:
        lat = pt.get('lat')
        lon = pt.get('lon')
        
        if lat is None or lon is None:
            print(f"   ⚠️ Skipping invalid point: {pt}")
            continue
            
        x, z = lib.project_to_game(lat, lon, origin_lat, origin_lon)
        
        results.append({
            "lat": lat,
            "lon": lon,
            "x": x,
            "z": z
        })

    with open(output_path, 'w') as f:
        json.dump(results, f, indent=2)
        
    print(f"✅ Projection complete. Output written to {output_path}")

def generate_test_points(count=10, origin_lat=48.5, origin_lon=-122.2):
    """Generates synthetic test points around the origin."""
    points = []
    # 1. The Origin itself
    points.append({"lat": origin_lat, "lon": origin_lon})
    
    # 2. Points at rough cardinal directions (~1km out)
    # 1 deg lat ~ 111km -> 0.01 deg ~ 1.1km
    points.append({"lat": origin_lat + 0.01, "lon": origin_lon}) # North
    points.append({"lat": origin_lat - 0.01, "lon": origin_lon}) # South
    points.append({"lat": origin_lat, "lon": origin_lon + 0.01}) # East
    points.append({"lat": origin_lat, "lon": origin_lon - 0.01}) # West
    
    return points

def main():
    parser = argparse.ArgumentParser(description="Generate Projected Coordinates for Parity Check")
    parser.add_argument("--input", help="Path to input JSON file (optional)")
    parser.add_argument("--output", default="projection_reference.json", help="Path to output JSON file")
    parser.add_argument("--origin-lat", type=float, default=48.50, help="Theatre Origin Latitude")
    parser.add_argument("--origin-lon", type=float, default=-122.22, help="Theatre Origin Longitude")
    parser.add_argument("--generate", action="store_true", help="Generate synthetic test points instead of reading file")
    
    args = parser.parse_args()
    
    if args.generate:
        print("🎲 Generating synthetic test points...")
        data = generate_test_points(origin_lat=args.origin_lat, origin_lon=args.origin_lon)
        # Write temp input file
        input_path = "temp_points_input.json"
        with open(input_path, 'w') as f:
            json.dump(data, f, indent=2)
        process_points(input_path, args.output, args.origin_lat, args.origin_lon)
        os.remove(input_path)
    elif args.input:
        process_points(args.input, args.output, args.origin_lat, args.origin_lon)
    else:
        print("❌ Error: Must specify --input or --generate")
        parser.print_help()
        sys.exit(1)

if __name__ == "__main__":
    main()