"""
@file scripts/foundation/logic.py
@stamp 2026-01-23T17:35:00+08:00
@architectural-role Business Logic
@description Generates the 'Level 0' Logic Map (Splat Map).
             Updated to ensure only STRICT Forest regions (Green) trigger 
             movement penalties, while Farmland (Yellow) remains traversable.
@core-principles
  1. DATA DENSITY: Packs physical properties (Speed, Cover, Type) into RGB channels.
  2. DEPTH BUFFERING: Uses Distance Transform on strict forest mask only.
  3. TRAVERSABILITY: Farmland is visual-only in monolith, effectively 'open' in logic map.
@api-declaration
  - generate_logic_map(manifest: dict) -> str | None
@contract
  assertions:
    purity: mutates
    state_ownership: none
    external_io: https_apis
"""

import os
import sys
import numpy as np
import cv2
from PIL import Image, ImageDraw

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network
import config

# --- CONSTANTS ---
LOGIC_RES = config.TEXTURE_SIZE # 2048px
METERS_PER_PIXEL = lib.THEATRE_SIZE_M / LOGIC_RES

# Forest Depth Thresholds
DEPTH_EDGE_M = 50.0   # 0-50m
DEPTH_DEEP_M = 250.0  # 50-250m

def generate_logic_map(manifest):
    """
    Downloads OSM data and rasterizes the strategic logic map.
    If 'use_usgs_landcover' is True, uses the NLCD raster for vegetation logic.
    """
    tid = manifest['id']
    base_dir = manifest['base_path']
    origin = manifest['origin']
    
    use_landcover = manifest.get('use_usgs_landcover', False)
    
    lib.logger.info("📡 Generating Strategic Logic Map...")
    if use_landcover:
        lib.logger.info("   🇺🇸 NLCD Mode: Using Raster Land Cover for vegetation physics.")
    
    lib.logger.info(f"   📏 Resolution: {LOGIC_RES}px (~{METERS_PER_PIXEL:.1f}m/px)")
    
    # 1. Calculate Bounds
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'])
    
    # 2. OSM Query
    forest_ql = ""
    if not use_landcover:
        forest_ql = f"""
        way["natural"~"wood|scrub"]({s},{w},{n},{e});
        way["landuse"~"forest|orchard"]({s},{w},{n},{e});
        relation["natural"~"wood|scrub"]({s},{w},{n},{e});
        relation["landuse"~"forest"]({s},{w},{n},{e});
        """

    query = f"""[out:json][timeout:180];(
      way["highway"~"motorway|trunk|primary|secondary|tertiary|residential|track|service"]({s},{w},{n},{e});
      way["waterway"~"river|stream|canal"]({s},{w},{n},{e});
      way["natural"~"water|coastline"]({s},{w},{n},{e});
      way["building"]({s},{w},{n},{e});
      relation["natural"~"water"]({s},{w},{n},{e});
      {forest_ql}
    );(._;>;);out body;"""
    
    try:
        osm = network.query_overpass(query)
    except Exception as err:
        lib.logger.error(f"   ❌ Logic Map failed during OSM query: {err}")
        return None

    # 3. Project Nodes
    node_map = {}
    for el in osm['elements']:
        if el['type'] == 'node':
            gx, gz = lib.project_to_game(el['lat'], el['lon'], origin['lat'], origin['lon'])
            node_map[el['id']] = lib.world_to_pixel(gx, gz, LOGIC_RES)

    # 4. Parse Relations
    way_inheritance = {}
    for el in osm['elements']:
        if el['type'] == 'relation' and 'members' in el:
            tags = el.get('tags', {})
            for member in el['members']:
                if member['type'] == 'way':
                    way_inheritance[member['ref']] = tags

    # 5. Segregate Elements
    water_polys = []
    water_lines = []
    forest_polys = []
    building_polys = []
    road_lines = []
    
    for el in osm['elements']:
        if el['type'] != 'way' or 'nodes' not in el: continue
        
        pts = [node_map[nid] for nid in el['nodes'] if nid in node_map]
        if len(pts) < 2: continue
        
        tags = el.get('tags', {})
        inherited = way_inheritance.get(el['id'], {})
        
        def has_tag(key, values):
            val1 = tags.get(key)
            val2 = inherited.get(key)
            return (val1 in values) or (val2 in values)

        if has_tag('natural', ['water', 'coastline']) or has_tag('waterway', ['riverbank']):
            water_polys.append(pts)
        elif has_tag('waterway', ['river', 'stream', 'canal']):
            width = 3 if has_tag('waterway', ['river']) else 1
            water_lines.append((pts, width))
        elif 'building' in tags:
            building_polys.append(pts)
        elif 'highway' in tags:
            road_lines.append((pts, tags['highway']))
        elif not use_landcover:
            if (has_tag('natural', ['wood', 'scrub']) or 
                has_tag('landuse', ['forest', 'orchard'])):
                forest_polys.append(pts)

    # 6. Generate Forest Depth Layer
    base_r = np.full((LOGIC_RES, LOGIC_RES), 128, dtype=np.uint8)
    base_g = np.zeros((LOGIC_RES, LOGIC_RES), dtype=np.uint8)
    base_b = np.zeros((LOGIC_RES, LOGIC_RES), dtype=np.uint8)
    
    forest_mask_arr = None

    # --- VEGETATION MASK GENERATION ---
    if use_landcover:
        # A. Raster Path (NLCD)
        nlcd_path = os.path.join(base_dir, "landcover_global.png")
        if os.path.exists(nlcd_path):
            try:
                lib.logger.info("   🌲 Processing NLCD Raster for physics...")
                with Image.open(nlcd_path) as img:
                    img = img.convert('RGB').resize((LOGIC_RES, LOGIC_RES))
                    data = np.array(img)
                    
                    # Convert RGB to HSV
                    hsv = cv2.cvtColor(data, cv2.COLOR_RGB2HSV)
                    
                    # STRICT FOREST FILTER (H: 60-140)
                    # This purposefully excludes Farmland (H: 15-55) so units can drive there.
                    lower_forest = np.array([60, 20, 20])
                    upper_forest = np.array([140, 255, 255])
                    
                    forest_mask_arr = cv2.inRange(hsv, lower_forest, upper_forest)
                    forest_mask_arr = (forest_mask_arr > 0).astype(np.uint8)
                    
            except Exception as e:
                lib.logger.error(f"   ⚠️ Failed to process NLCD logic: {e}")
    else:
        # B. Vector Path (OSM)
        if forest_polys:
            forest_mask = Image.new('L', (LOGIC_RES, LOGIC_RES), 0)
            mask_draw = ImageDraw.Draw(forest_mask)
            for pts in forest_polys:
                if len(pts) >= 3:
                    mask_draw.polygon(pts, fill=1)
            forest_mask_arr = np.array(forest_mask)

    # --- DEPTH GRADIENT CALCULATION ---
    if forest_mask_arr is not None:
        dist_px = cv2.distanceTransform(forest_mask_arr, cv2.DIST_L2, 5)
        dist_m = dist_px * METERS_PER_PIXEL
        
        is_forest = forest_mask_arr == 1
        
        base_g[is_forest] = 255
        
        r_forest = base_r.copy()
        r_forest[is_forest & (dist_m <= DEPTH_EDGE_M)] = 100
        r_forest[is_forest & (dist_m > DEPTH_EDGE_M) & (dist_m <= DEPTH_DEEP_M)] = 40
        r_forest[is_forest & (dist_m > DEPTH_DEEP_M)] = 0
        
        base_r = r_forest

    # Combine back to PIL Image
    rgb = np.dstack((base_r, base_g, base_b))
    img = Image.fromarray(rgb, mode='RGB')
    draw = ImageDraw.Draw(img)

    # 7. Rasterize Remaining Layers
    for pts in water_polys:
        if len(pts) >= 3:
            draw.polygon(pts, fill=(0, 0, 255))
    
    for pts, width in water_lines:
        draw.line(pts, fill=(0, 0, 255), width=width)

    for pts in building_polys:
        if len(pts) >= 3:
            draw.polygon(pts, fill=(0, 0, 200))

    for pts, hw_type in road_lines:
        width = 2
        col = (128, 0, 0)
        
        if hw_type in ['motorway', 'trunk']: 
            col = (255, 0, 0); width = 6
        elif hw_type in ['primary', 'secondary']: 
            col = (200, 0, 0); width = 5
        elif hw_type in ['tertiary', 'residential']: 
            col = (180, 0, 0); width = 3
        elif hw_type == 'track':
            col = (100, 0, 0); width = 2
            
        draw.line(pts, fill=col, width=width)

    # 8. Ocean Override
    override_path = os.path.join(base_dir, "ocean_override.png")
    if os.path.exists(override_path):
        lib.logger.info("   🌊 Applying Ocean Override mask...")
        try:
            mask = Image.open(override_path).convert('L').resize((LOGIC_RES, LOGIC_RES))
            water_fill = Image.new('RGB', (LOGIC_RES, LOGIC_RES), (0, 0, 255))
            img = Image.composite(img, water_fill, mask)
        except Exception as e:
            lib.logger.warning(f"   ⚠️ Failed to apply ocean override: {e}")

    output_path = os.path.join(base_dir, "data.png")
    img.save(output_path)
    
    lib.logger.info(f"   ✅ Logic Map ready: {output_path}")
    return output_path