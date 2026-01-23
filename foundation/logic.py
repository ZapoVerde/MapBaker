"""
@file scripts/foundation/logic.py
@stamp 2025-12-29T17:06:00+08:00
@architectural-role Business Logic
@description Generates the 'Level 0' Logic Map (Splat Map).
             Queries OSM vector data and rasterizes it into a 2048px RGB PNG.
             Updates: Fixed Farmland/Park classification, Ocean Override, and Network Separation.
@core-principles
  1. DATA DENSITY: Packs three distinct physical properties into one texture lookup.
  2. LAYER PRIORITY: Enforces draw order (Water > Buildings > Roads) to ensure valid physics.
  3. TACTICAL REALISM: Farmland is Open Ground (No Cover), Forests are Cover.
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
from PIL import Image, ImageDraw

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network
import config

# --- CONSTANTS ---
LOGIC_RES = config.TEXTURE_SIZE # 2048px

def generate_logic_map(manifest):
    """
    Downloads OSM data and rasterizes the strategic logic map.
    
    Args:
        manifest (dict): Loaded theatre manifest.
    
    Returns:
        str: Path to the generated 'data.png', or None on failure.
    """
    tid = manifest['id']
    base_dir = manifest['base_path']
    origin = manifest['origin']
    
    lib.logger.info("📡 Generating Strategic Logic Map (OSM)...")
    
    # 1. Calculate Bounds
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'])
    
    # 2. OSM Query
    query = f"""[out:json][timeout:180];(
      way["highway"~"motorway|trunk|primary|secondary|tertiary|residential|track|service"]({s},{w},{n},{e});
      way["waterway"~"river|stream|canal"]({s},{w},{n},{e});
      way["natural"~"water|coastline|wood|scrub"]({s},{w},{n},{e});
      way["landuse"~"forest|orchard"]({s},{w},{n},{e});
      way["building"]({s},{w},{n},{e});
      relation["natural"~"water|wood|scrub"]({s},{w},{n},{e});
      relation["landuse"~"forest"]({s},{w},{n},{e});
    );(._;>;);out body;"""
    
    try:
        # USE NEW NETWORK MODULE
        osm = network.query_overpass(query)
    except Exception as err:
        lib.logger.error(f"   ❌ Logic Map failed during OSM query: {err}")
        return None

    # 3. Setup Rasterizer
    # Background: R=128 (Offroad Speed), G=0 (No Cover), B=0 (Ground)
    img = Image.new('RGB', (LOGIC_RES, LOGIC_RES), (128, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # 4. Project Nodes
    cx, cy = lib.latlon_to_mercator(origin['lat'], origin['lon'])
    cos_lat = manifest['projection']['cosLat']
    
    node_map = {}
    for el in osm['elements']:
        if el['type'] == 'node':
            gx, gz = lib.project_to_game(el['lat'], el['lon'], origin['lat'], origin['lon'])
            node_map[el['id']] = lib.world_to_pixel(gx, gz, LOGIC_RES)

    # 5. Parse Relations
    way_inheritance = {}
    for el in osm['elements']:
        if el['type'] == 'relation' and 'members' in el:
            tags = el.get('tags', {})
            for member in el['members']:
                if member['type'] == 'way':
                    way_inheritance[member['ref']] = tags

    # 6. Segregate Elements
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

        # Classification Logic
        if has_tag('natural', ['water', 'coastline']) or has_tag('waterway', ['riverbank']):
            water_polys.append(pts)
            
        elif has_tag('waterway', ['river', 'stream', 'canal']):
            # Narrower streams
            width = 3 if has_tag('waterway', ['river']) else 1
            water_lines.append((pts, width))
        
        elif 'building' in tags:
            building_polys.append(pts)
            
        # Only true cover sources: Woods, Forests, Orchards, Scrub
        elif (has_tag('natural', ['wood', 'scrub']) or 
              has_tag('landuse', ['forest', 'orchard'])):
            forest_polys.append(pts)
            
        elif 'highway' in tags:
            road_lines.append((pts, tags['highway']))

    # 7. Rasterize Layers (Draw Order matters)

    # Layer 1: Vegetation (Cover)
    # G=255 (High Cover), R=50 (Slow)
    for pts in forest_polys:
        if len(pts) >= 3:
            draw.polygon(pts, fill=(50, 255, 0))

    # Layer 2: Water (Blocker)
    # R=0 (Blocked), B=255 (Type)
    for pts in water_polys:
        if len(pts) >= 3:
            draw.polygon(pts, fill=(0, 0, 255))
    
    for pts, width in water_lines:
        draw.line(pts, fill=(0, 0, 255), width=width)

    # Layer 3: Buildings (Structure)
    # R=0 (Blocked), B=200 (Type)
    for pts in building_polys:
        if len(pts) >= 3:
            draw.polygon(pts, fill=(0, 0, 200))

    # Layer 4: Roads (Speed)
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

    # 8. Ocean Override (Manual Mask)
    # Expects: White=Land, Black=Water
    override_path = os.path.join(base_dir, "ocean_override.png")
    if os.path.exists(override_path):
        lib.logger.info("   🌊 Applying Ocean Override mask...")
        try:
            mask = Image.open(override_path).convert('L').resize((LOGIC_RES, LOGIC_RES))
            # Blue water fill
            water_fill = Image.new('RGB', (LOGIC_RES, LOGIC_RES), (0, 0, 255))
            # Composite: Where mask is White (Land), keep img. Where Black (Water), use water_fill.
            img = Image.composite(img, water_fill, mask)
        except Exception as e:
            lib.logger.warning(f"   ⚠️ Failed to apply ocean override: {e}")
    else:
        lib.logger.info(f"   ℹ️  No ocean_override.png found at {override_path}. Skipping mask.")

    # 9. Save
    output_path = os.path.join(base_dir, "data.png")
    img.save(output_path)
    
    lib.logger.info(f"   ✅ Logic Map ready: {output_path}")
    return output_path