"""
@file scripts/foundation/logic.py
@stamp 2026-01-23T23:30:00+08:00
@architectural-role Business Logic (Strategic Data)
@description Generates the 'data.png' Logic Map with Deep Forest analysis.
             Rasterizes vector data into specific color channels:
             - RED: Speed (0 = Impassable, 255 = Highway).
             - GREEN: Cover (0 = Open, 255 = Bunker/Deep Forest).
             - BLUE: Type (0 = Ground, 200 = Building, 255 = Water).
             
             Implements "Deep Woods" logic: Areas > 50m from a forest edge become impassable
             unless traversed by a road.
@core-principles
  1. DATA ENCODING: R=Speed, G=Cover, B=Type.
  2. DEPTH ANALYSIS: Uses cv2.distanceTransform to detect deep wilderness.
  3. LAYER PRIORITY: Roads > Water > Buildings > Forest > Ground.
@api-declaration
  - generate_logic_map(manifest: dict) -> str
@contract
  assertions:
    purity: mutates
    state_ownership: none
    external_io: [file_read, file_write]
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

# --- GAMEPLAY CONSTANTS ---
# Red Channel (Speed)
SPEED_HWY = 255
SPEED_PRI = 200
SPEED_SEC = 150
SPEED_TRK = 100
SPEED_OFFROAD = 60
SPEED_FOREST_EDGE = 40
SPEED_IMPASSABLE = 0

# Green Channel (Cover)
COVER_FOREST_DEEP = 255
COVER_FOREST_EDGE = 200
COVER_BUILDING = 255
COVER_OPEN = 0

# Blue Channel (Type)
TYPE_WATER = 255
TYPE_BUILDING = 200
TYPE_GROUND = 0

# Forest Logic
DEPTH_EDGE_M = 50.0 # Meters from edge where forest becomes impassable

def generate_logic_map(manifest):
    """
    Rasterizes the Strategic Logic Map (data.png) with Deep Forest occlusion.
    """
    tid = manifest['id']
    base_dir = manifest['base_path']
    origin = manifest['origin']
    
    # 1. Setup Canvas
    size = config.VISUAL_TEXTURE_SIZE 
    meters_per_pixel = lib.THEATRE_SIZE_M / size
    
    # Background: Offroad Speed, No Cover, Ground Type
    # We work with Numpy arrays for the base layers to allow masking
    base_r = np.full((size, size), SPEED_OFFROAD, dtype=np.uint8)
    base_g = np.full((size, size), COVER_OPEN, dtype=np.uint8)
    base_b = np.full((size, size), TYPE_GROUND, dtype=np.uint8)
    
    lib.logger.info(f"🧠 Generating Logic Map for '{tid}' ({size}x{size})...")

    # 2. Fetch Data
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'])
    
    # We explicitly fetch vegetation vectors if NLCD is off, otherwise rely on raster
    use_landcover = manifest.get('use_usgs_landcover', False)
    forest_ql = ""
    if not use_landcover:
        forest_ql = f"""
        way["natural"~"wood|scrub"]({s},{w},{n},{e});
        way["landuse"~"forest|orchard"]({s},{w},{n},{e});
        """

    query = f"""
    [out:json][timeout:180];
    (
      way["highway"~"motorway|trunk|primary|secondary|tertiary|track|service"]({s},{w},{n},{e});
      way["natural"="water"]({s},{w},{n},{e});
      relation["natural"="water"]({s},{w},{n},{e});
      way["building"]({s},{w},{n},{e});
      {forest_ql}
    );
    (._;>;);
    out body;
    """
    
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
            px, py = lib.world_to_pixel(gx, gz, size)
            node_map[el['id']] = (px, py)

    # 4. Parse Vectors
    features = {
        'water': [],
        'forest_vec': [],
        'roads': [],
        'buildings': []
    }
    
    for el in osm['elements']:
        if el['type'] == 'way' and 'nodes' in el:
            pts = [node_map[nid] for nid in el['nodes'] if nid in node_map]
            if len(pts) < 2: continue
            
            tags = el.get('tags', {})
            
            if 'building' in tags:
                features['buildings'].append(pts)
            elif 'highway' in tags:
                features['roads'].append((pts, tags['highway']))
            elif tags.get('natural') == 'water':
                features['water'].append(pts)
            elif not use_landcover and (tags.get('natural') == 'wood' or tags.get('landuse') == 'forest'):
                features['forest_vec'].append(pts)

    # --- 5. FOREST DEPTH ANALYSIS (The Core Logic) ---
    forest_mask_arr = None

    if use_landcover:
        # A. Raster Path (NLCD)
        nlcd_path = os.path.join(base_dir, "landcover_global.png")
        if os.path.exists(nlcd_path):
            try:
                lib.logger.info("   🌲 Analyzing NLCD Depth...")
                with Image.open(nlcd_path) as img:
                    img = img.convert('RGB').resize((size, size), resample=Image.NEAREST)
                    data = np.array(img)
                    hsv = cv2.cvtColor(data, cv2.COLOR_RGB2HSV)
                    thresh = config.NLCD_THRESHOLDS['FOREST']
                    forest_mask_arr = cv2.inRange(hsv, thresh['LOWER'], thresh['UPPER'])
            except Exception as e:
                lib.logger.error(f"   ⚠️ NLCD Error: {e}")
    else:
        # B. Vector Path (OSM)
        if features['forest_vec']:
            lib.logger.info("   🌲 Analyzing Vector Depth...")
            forest_img = Image.new('L', (size, size), 0)
            d = ImageDraw.Draw(forest_img)
            for pts in features['forest_vec']:
                if len(pts) > 2: d.polygon(pts, fill=255)
            forest_mask_arr = np.array(forest_img)

    # Apply Distance Transform
    if forest_mask_arr is not None:
        # Distance from zero pixels (non-forest). So inside forest, distance increases.
        dist_px = cv2.distanceTransform(forest_mask_arr, cv2.DIST_L2, 5)
        dist_m = dist_px * meters_per_pixel
        
        is_forest = forest_mask_arr > 0
        
        # Rule 1: Edge (0 - 50m) -> Slow speed, Good cover
        mask_edge = is_forest & (dist_m <= DEPTH_EDGE_M)
        base_r[mask_edge] = SPEED_FOREST_EDGE
        base_g[mask_edge] = COVER_FOREST_EDGE
        
        # Rule 2: Deep Woods (> 50m) -> Impassable, Max cover
        mask_deep = is_forest & (dist_m > DEPTH_EDGE_M)
        base_r[mask_deep] = SPEED_IMPASSABLE
        base_g[mask_deep] = COVER_FOREST_DEEP

    # --- 6. COMPOSITE OVERLAYS (Vector Priorities) ---
    # Convert back to PIL for vector drawing (easier than cv2 poly)
    # Combine channels
    rgb = np.dstack((base_r, base_g, base_b))
    img = Image.fromarray(rgb, mode='RGB')
    draw = ImageDraw.Draw(img)

    # A. Water (Blocks movement)
    for pts in features['water']:
        if len(pts) > 2:
            draw.polygon(pts, fill=(SPEED_IMPASSABLE, COVER_OPEN, TYPE_WATER))

    # B. Buildings (Block vehicles, High Cover)
    for pts in features['buildings']:
        if len(pts) > 2:
            draw.polygon(pts, fill=(SPEED_IMPASSABLE, COVER_BUILDING, TYPE_BUILDING))

    # C. Roads (The "Cut Through")
    # Must be drawn LAST to cut through Deep Forest and Water
    for pts, hw_type in features['roads']:
        width = 4
        speed = SPEED_SEC
        
        if hw_type in ['motorway', 'trunk']:
            speed = SPEED_HWY; width = 8
        elif hw_type == 'primary':
            speed = SPEED_PRI; width = 6
        elif hw_type == 'track':
            speed = SPEED_TRK; width = 3
            
        # Draw Line: R=Speed, G=0 (Roads have no cover), B=Ground
        draw.line(pts, fill=(speed, COVER_OPEN, TYPE_GROUND), width=width)

    # D. Ocean Override (Optional)
    override_path = os.path.join(base_dir, "ocean_override.png")
    if os.path.exists(override_path):
        try:
            mask = Image.open(override_path).convert('L').resize((size, size))
            water_fill = Image.new('RGB', (size, size), (SPEED_IMPASSABLE, COVER_OPEN, TYPE_WATER))
            img = Image.composite(img, water_fill, mask)
        except Exception:
            pass

    # 7. Save
    out_path = os.path.join(base_dir, "data.png")
    img.save(out_path)
    
    lib.logger.info(f"   ✅ Logic Map saved: {out_path}")
    return out_path