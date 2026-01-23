"""
@file scripts/baking/fetcher.py
@stamp 2026-01-23T13:23:00+08:00
@architectural-role Data Ingestion (Pipeline)
@description Handles the acquisition of raw vector data from OpenStreetMap.
             Fetches Buildings, Roads, and now 'Micro-Cover' (Hedges, Tree Rows, Scrub)
             to support Z18 tactical fidelity via physical geometry.
@core-principles
  1. RAW INGESTION: Fetches data as-is from OSM.
  2. A11 COMPLIANCE: Uses theatre_lib to project directly to Game Space (Z=South).
  3. COMPREHENSIVE: Retrieves all vectors needed for collision and emptiness checks.
@api-declaration
  - fetch_vectors(manifest) -> dict
@contract
  assertions:
    purity: stateful
    state_ownership: none
    external_io: [https_apis]
"""

import sys
import os

# Ensure siblings can be imported when running from parent script
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network

# --- QUERY CONFIGURATION ---
# Fetches buildings, highways, and tactical vegetation/barriers.
# Timeout is generous (180s) to handle large theatres.
OVERPASS_QUERY = """
[out:json][timeout:180];
(
  way["building"]({s},{w},{n},{e});
  relation["building"]({s},{w},{n},{e});
  way["highway"~"motorway|trunk|primary|secondary|tertiary|residential|track|service"]({s},{w},{n},{e});
  way["barrier"~"hedge|wall|fence"]({s},{w},{n},{e});
  way["natural"~"tree_row|scrub"]({s},{w},{n},{e});
);
(._;>;);
out body;
"""

def fetch_vectors(manifest):
    """
    Retrieves all relevant vector footprints within the theatre bounds.
    
    Args:
        manifest (dict): The loaded theatre manifest containing bounds and projection data.
        
    Returns:
        dict: A dictionary containing lists of vector objects:
              {
                  'buildings':  [ { 'id': int, 'pts': [(x,z)...], 'tags': dict }, ... ],
                  'roads':      [ { 'id': int, 'pts': [(x,z)...], 'tags': dict }, ... ],
                  'vegetation': [ { 'id': int, 'pts': [(x,z)...], 'tags': dict }, ... ]
              }
    """
    lib.logger.info(f"📡 Fetching Vector Data for '{manifest['name']}'...")

    # 1. Calculate Bounds (Centralized)
    origin = manifest['origin']
    
    # Use the Single Source of Truth for theatre boundaries
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'])

    # 2. Execute Query
    query = OVERPASS_QUERY.format(s=s, w=w, n=n, e=e)
    try:
        response = network.query_overpass(query)
    except Exception as err:
        lib.logger.error(f"❌ Extraction Fault: {err}")
        return {'buildings': [], 'roads': [], 'vegetation': []}

    # 3. Process Nodes (Project to Game Space)
    origin_lat = origin['lat']
    origin_lon = origin['lon']
    
    node_map = {}
    for el in response['elements']:
        if el['type'] == 'node':
            # Project to Game Space (X=East+, Z=South+)
            gx, gz = lib.project_to_game(el['lat'], el['lon'], origin_lat, origin_lon)
            node_map[el['id']] = (gx, gz)

    # 4. Assemble Ways
    vectors = {
        'buildings': [],
        'roads': [],
        'vegetation': []
    }
    
    stats = {'buildings': 0, 'roads': 0, 'vegetation': 0, 'skipped': 0}
    
    for el in response['elements']:
        if el['type'] == 'way' and 'nodes' in el:
            pts = []
            valid_way = True
            for nid in el['nodes']:
                if nid in node_map:
                    pts.append(node_map[nid])
                else:
                    valid_way = False
                    break
            
            # Filter degenerate geometry
            if not valid_way or len(pts) < 2:
                stats['skipped'] += 1
                continue
                
            tags = el.get('tags', {})
            
            # Classification
            is_building = 'building' in tags
            is_road = 'highway' in tags
            # Micro-Cover: Barriers and Linear Vegetation
            is_veg = (
                tags.get('barrier') in ['hedge', 'wall', 'fence'] or
                tags.get('natural') in ['tree_row', 'scrub']
            )

            # Store based on type
            if is_building:
                if len(pts) >= 3:
                    # Ensure buildings are closed loops
                    if pts[0] != pts[-1]:
                        pts.append(pts[0])
                        
                    vectors['buildings'].append({
                        'id': el['id'],
                        'pts': pts,
                        'tags': tags
                    })
                    stats['buildings'] += 1
                else:
                    stats['skipped'] += 1
            
            elif is_veg:
                # Vegetation can be linear (rows) or closed (scrub areas)
                # Geometry processing will handle inflation/extrusion later
                vectors['vegetation'].append({
                    'id': el['id'],
                    'pts': pts,
                    'tags': tags
                })
                stats['vegetation'] += 1
                    
            elif is_road:
                # Roads do not need to be closed
                vectors['roads'].append({
                    'id': el['id'],
                    'pts': pts,
                    'tags': tags
                })
                stats['roads'] += 1

    lib.logger.info(f"   ✅ Retrieved {stats['buildings']} buildings, {stats['vegetation']} micro-cover, {stats['roads']} roads.")
    return vectors