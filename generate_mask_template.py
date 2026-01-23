"""
@file scripts/generate_mask_template.py
@stamp 2026-01-23T07:06:00+08:00
@architectural-role Tooling (Generator)
@description Generates a GeoJSON template for manual Ocean Mask creation.
             Outputs a "Viewport Polygon" (Canvas) and "Coastline Lines" (Guides)
             to facilitate the "Hybrid Strategy" for coastline definition.
@core-principles
  1. HYBRID WORKFLOW: Automates data gathering, relies on human intuition for closure.
  2. VISUAL GUIDES: Uses OSM Coastline vectors as red tracing guides.
  3. REGIONAL SCOPE: Generates masks intended for broader regions (e.g., Salish Sea).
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
from shapely.geometry import box, LineString, mapping

# Ensure local libs
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import theatre_lib as lib
import network

def generate_template(tid, name_suffix="mask"):
    try:
        manifest = lib.load_manifest(tid)
    except Exception as e:
        print(f"❌ Error: {e}")
        return

    print(f"🌎 Generating Mask Template for '{tid}'...")
    
    # 1. Calculate Bounds (with padding to ensure we cover the edges)
    # We grab a slightly larger area than the theatre to allow for panning
    origin = manifest['origin']
    size_m = lib.THEATRE_SIZE_M * 1.5 
    
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'], size_m)
    
    # 2. Fetch Coastlines
    print("   📡 Fetching raw coastlines from OSM...")
    query = f"""
    [out:json][timeout:180];
    way["natural"="coastline"]({s},{w},{n},{e});
    (._;>;);
    out body;
    """
    try:
        osm_data = network.query_overpass(query)
    except Exception as err:
        print(f"   ❌ Fetch failed: {err}")
        return

    # 3. Construct Features
    features = []

    # Feature A: The "Canvas" (The whole viewport as a Polygon)
    # User will carve this up.
    viewport_poly = box(w, s, e, n)
    features.append({
        "type": "Feature",
        "properties": {
            "name": "Viewport Canvas (Cut this)",
            "fill": "#0000ff",
            "fill-opacity": 0.3
        },
        "geometry": mapping(viewport_poly)
    })

    # Feature B: The Coastlines (LineStrings)
    # These are visual guides for where to cut.
    node_map = { n['id']: (n['lon'], n['lat']) for n in osm_data['elements'] if n['type'] == 'node' }
    
    count = 0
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
                        "name": "Coastline Guide",
                        "stroke": "#ff0000",
                        "stroke-width": 2
                    },
                    "geometry": mapping(LineString(coords))
                })
                count += 1

    # 4. Save
    out_dir = os.path.join("public", "assets", "common", "masks")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{name_suffix}_TEMPLATE.json")
    
    geojson = {
        "type": "FeatureCollection",
        "features": features
    }
    
    with open(out_path, 'w') as f:
        json.dump(geojson, f, indent=2)

    print(f"✅ Template saved: {out_path}")
    print(f"   found {count} coastline segments.")
    print("   👉 ACTION: Open in geojson.io. Use the Red lines to guide your Polygon drawing.")
    print("      Save the final Polygon (only the water part) as 'salish_sea.json'.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("theatre_id", help="Theatre ID to base bounds on")
    parser.add_argument("--name", default="salish_sea", help="Output filename prefix")
    args = parser.parse_args()
    
    generate_template(args.theatre_id, args.name)