"""
@file scripts/fetch_macro_vectors.py
@stamp 2026-01-23T17:15:00+08:00
@architectural-role Tooling (Data Ingestion)
@description Fetches massive regional coastline datasets (Macro-Regions).
             Defines the "Mother Map" for the Salish Sea to ensure coastline continuity.
             Bounds: 
               North: 50.0 (Past Vancouver BC)
               South: 47.0 (Past Seattle/Tacoma)
               West: -125.0 (Pacific Ocean)
               East: -121.0 (Cascades - CRITICAL FIX to prevent mainland leaking)
@api-declaration
  - fetch_macro_region(name, bounds) -> str
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem]
    external_io: [https_apis, file_write]
"""

import os
import sys
import json
import argparse
from shapely.geometry import LineString, mapping

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import theatre_lib as lib
import network

# --- CONFIGURATION ---
# Salish Sea Macro Region
# Covers: Vancouver Island, Olympic Peninsula, Puget Sound, Fraser Valley
MACRO_REGIONS = {
    "salish_sea": {
        "s": 47.0,   # South of Olympia/Tacoma
        "w": -125.0, # West of Cape Flattery
        "n": 50.0,   # North of Vancouver/Squamish
        "e": -121.0  # East of Glacier Peak (Deep in Cascades)
    }
}

def fetch_macro_region(name, bounds):
    """
    Queries Overpass for the entire macro region and saves a GeoJSON FeatureCollection.
    """
    lib.logger.info(f"🌎 Fetching Macro-Region Vectors: '{name}'")
    lib.logger.info(f"   Bounds: {bounds}")

    # 1. Construct Query
    # We increase timeout to 5 minutes because this is a massive dataset.
    query = f"""
    [out:json][timeout:300];
    way["natural"="coastline"]({bounds['s']},{bounds['w']},{bounds['n']},{bounds['e']});
    (._;>;);
    out body;
    """

    try:
        # Use existing network infrastructure with caching
        osm_data = network.query_overpass(query, timeout=300)
    except Exception as e:
        lib.logger.error(f"❌ Failed to fetch macro region: {e}")
        return None

    # 2. Convert to GeoJSON (LineStrings)
    lib.logger.info("   🔄 Processing vectors...")
    node_map = {}
    for el in osm_data['elements']:
        if el['type'] == 'node':
            node_map[el['id']] = (el['lon'], el['lat']) # GeoJSON is Lon, Lat

    features = []
    skipped = 0
    
    for el in osm_data['elements']:
        if el['type'] == 'way':
            coords = []
            for nid in el['nodes']:
                if nid in node_map:
                    coords.append(node_map[nid])
            
            if len(coords) > 1:
                features.append({
                    "type": "Feature",
                    "properties": {
                        "osm_id": el['id'],
                        "type": "coastline"
                    },
                    "geometry": mapping(LineString(coords))
                })
            else:
                skipped += 1

    lib.logger.info(f"   ✅ Extracted {len(features)} coastline segments (Skipped {skipped} degenerate).")

    # 3. Save Artifact
    out_dir = os.path.join("public", "assets", "common", "vectors")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{name}.geojson")
    
    geojson = {
        "type": "FeatureCollection",
        "name": name,
        "features": features
    }
    
    with open(out_path, 'w') as f:
        json.dump(geojson, f, indent=2)
        
    lib.logger.info(f"   💾 Saved Macro-Coastline: {out_path}")
    return out_path

def main():
    parser = argparse.ArgumentParser(description="Fetch Macro-Region Coastlines")
    parser.add_argument("--region", default="salish_sea", help="Predefined region name")
    
    args = parser.parse_args()
    
    bounds = MACRO_REGIONS.get(args.region)
    if not bounds:
        lib.logger.error(f"Unknown region '{args.region}'")
        sys.exit(1)
        
    fetch_macro_region(args.region, bounds)

if __name__ == "__main__":
    main()