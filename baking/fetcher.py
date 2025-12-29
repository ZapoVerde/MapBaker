"""
@file scripts/baking/fetcher.py
@stamp 2025-12-25T22:30:00Z
@architectural-role Data Ingestion (Pipeline)
@description Handles the acquisition of raw vector data from OpenStreetMap.
             Responsible for querying the Overpass API and projecting raw Lat/Lon
             nodes into the theatre's Game Space (AEQD) coordinate system.
@core-principles
1. RAW INGESTION: Fetches data as-is from OSM. Does not perform triangulation or clipping.
2. A11 COMPLIANCE: Uses theatre_lib to project directly to Game Space (Z=South).
3. BOUNDARY CONSISTENCY: Uses centralized bounding box logic to match Foundation assets.
"""

import sys
import os

# Ensure siblings can be imported when running from parent script
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib

# --- QUERY CONFIGURATION ---
# Fetches buildings and relevant tags.
# Timeout is generous (180s) to handle large theatres.
OVERPASS_QUERY = """
[out:json][timeout:180];
(
  way["building"]({s},{w},{n},{e});
  relation["building"]({s},{w},{n},{e});
);
(._;>;);
out body;
"""

def fetch_buildings(manifest):
    """
    Retrieves all building footprints within the theatre bounds from OSM.
    
    Args:
        manifest (dict): The loaded theatre manifest containing bounds and projection data.
        
    Returns:
        list: A list of dicts, where each dict represents a building with:
              - 'id': OSM ID (int)
              - 'pts': List of (x, z) tuples in Game Meters (Z is South+).
              - 'tags': Dictionary of OSM tags (height, type, etc).
    """
    lib.logger.info(f"📡 Fetching Vector Data for '{manifest['name']}'...")

    # 1. Calculate Bounds (Centralized)
    origin = manifest['origin']
    
    # Use the Single Source of Truth for theatre boundaries
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'])

    # 2. Execute Query
    query = OVERPASS_QUERY.format(s=s, w=w, n=n, e=e)
    try:
        response = lib.query_overpass(query)
    except Exception as err:
        lib.logger.error(f"❌ Extraction Fault: {err}")
        return []

    # 3. Process Nodes (Project to Game Space)
    cx, cy = lib.latlon_to_mercator(origin['lat'], origin['lon'])
    cos_lat = manifest['projection']['cosLat']
    
    node_map = {}
    for el in response['elements']:
        if el['type'] == 'node':
            # Project to Game Space (X=East+, Z=South+)
            # Uses A11 compliant logic from theatre_lib
            gx, gz = lib.project_to_game(el['lat'], el['lon'], cx, cy, cos_lat)
            node_map[el['id']] = (gx, gz)

    # 4. Assemble Ways (Polygons)
    buildings = []
    skipped = 0
    
    for el in response['elements']:
        if el['type'] == 'way' and 'nodes' in el:
            # Resolve coordinates
            pts = []
            valid_way = True
            for nid in el['nodes']:
                if nid in node_map:
                    pts.append(node_map[nid])
                else:
                    # Incomplete geometry (missing nodes in response)
                    valid_way = False
                    break
            
            if valid_way and len(pts) >= 3:
                # Close the loop if needed
                if pts[0] != pts[-1]:
                    pts.append(pts[0])
                
                buildings.append({
                    'id': el['id'],
                    'pts': pts,
                    'tags': el.get('tags', {})
                })
            else:
                skipped += 1

    lib.logger.info(f"   ✅ Retrieved {len(buildings)} buildings (Skipped {skipped} incomplete/degenerate).")
    return buildings