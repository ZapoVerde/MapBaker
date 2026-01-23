"""
@file scripts/foundation/visuals_core.py
@stamp 2026-01-23T17:45:00+08:00
@architectural-role Business Logic (Orchestrator)
@description The Master Visuals Controller. 
             Optimized to skip expensive Vector Topology (Stamping/Masking) when 
             NLCD Land Cover is available to provide the water layer.
@core-principles
  1. SOURCE FLEXIBILITY: Toggles between OSM and USGS for both Hydro and Landcover.
  2. PERFORMANCE: Bypasses vector flood-fill if NLCD raster is authoritative.
  3. COMPOSITE INTEGRITY: Retains vector lines for sharp edges even when using NLCD fill.
@api-declaration
  - generate_visual_monolith(manifest: dict) -> str | None
@contract
  assertions:
    purity: mutates
    state_ownership: none
    external_io: [https_apis, file_read, file_write]
"""

import os
import sys
import json

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network
import config
from foundation import visuals_topology as topo
from foundation import visuals_renderer as render
from foundation import fetch_usgs
from foundation import fetch_nlcd

# --- CONSTANTS ---
FINAL_SIZE = config.VISUAL_TEXTURE_SIZE # 4096px
STAMP_BUFFER_M = 10000.0 

def load_macro_coastlines(manifest):
    """
    Attempts to load and stamp coastline vectors from a shared Macro-Region file.
    Returns list of projected point lists [(gx, gz)...] or None if not used.
    """
    region = manifest.get('macro_region')
    if not region:
        return None
        
    path = os.path.join("public", "assets", "common", "vectors", f"{region}.geojson")
    if not os.path.exists(path):
        lib.logger.warning(f"   ⚠️  Macro region '{region}' defined but {path} not found.")
        return None
        
    lib.logger.info(f"   🗺️  Stamping coastline from Mother Map: {region}")
    
    with open(path, 'r') as f:
        geojson = json.load(f)
        
    origin = manifest['origin']
    stamped_lines = []
    
    # Filter bounds (Theatre Size + Buffer)
    half = lib.THEATRE_SIZE_M / 2.0 + STAMP_BUFFER_M
    min_x, min_z = -half, -half
    max_x, max_z = half, half
    
    count = 0
    
    for feature in geojson['features']:
        coords = feature['geometry']['coordinates']
        projected = []
        in_bounds = False
        
        for lon, lat in coords:
            gx, gz = lib.project_to_game(lat, lon, origin['lat'], origin['lon'])
            projected.append((gx, gz))
            
            # Simple AABB check
            if min_x <= gx <= max_x and min_z <= gz <= max_z:
                in_bounds = True
                
        if in_bounds:
            stamped_lines.append(projected)
            count += 1
            
    lib.logger.info(f"      Stamped {count} segments from macro region.")
    return stamped_lines

def generate_visual_monolith(manifest):
    """
    Orchestrates the generation of the Level 0 Visual Assets.
    """
    tid = manifest['id']
    base_dir = manifest['base_path']
    origin = manifest['origin']
    
    lib.logger.info(f"🎨 Visual Pipeline Started for '{tid}'")
    
    # Feature Flags
    use_hydro = manifest.get('use_usgs_hydro', False)
    use_landcover = manifest.get('use_usgs_landcover', False)
    
    if use_hydro: lib.logger.info("   🇺🇸 USGS Hydrography Enabled (NHDPlus HR)")
    if use_landcover: lib.logger.info("   🇺🇸 USGS Land Cover Enabled (NLCD 2021)")

    # --- STEP 0: MACRO STAMPING (Skip if NLCD) ---
    # If using NLCD, we don't need the macro region to seal the ocean mask.
    macro_coastline = None
    if not use_landcover:
        macro_coastline = load_macro_coastlines(manifest)
    else:
        lib.logger.info("   ⏩ NLCD Active: Skipping Macro Coastline Stamping.")

    # If we didn't load macro lines (either skipped or failed), we rely on OSM local lines.
    use_osm_coast = (macro_coastline is None)

    # --- STEP 1: INGEST (Local Detail) ---
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'])
    
    # Construct QL - FIX: Added 'f' prefix for string interpolation
    coastline_ql = f'way["natural"="coastline"]({s},{w},{n},{e});' if use_osm_coast else ''
    
    # Water Query (Skip if USGS)
    water_ql = ""
    if not use_hydro:
        water_ql = f"""
        way["waterway"~"river|stream|canal"]({s},{w},{n},{e});
        way["natural"="water"]["water"!="sea"]["water"!="ocean"]({s},{w},{n},{e});
        relation["natural"="water"]["water"!="sea"]["water"!="ocean"]({s},{w},{n},{e});
        relation["waterway"="riverbank"]({s},{w},{n},{e});
        """
        
    # Forest Query (Skip if USGS NLCD)
    forest_ql = ""
    if not use_landcover:
        forest_ql = f"""
        way["natural"~"wood|scrub"]({s},{w},{n},{e});
        way["landuse"~"forest|orchard"]({s},{w},{n},{e});
        """

    query = f"""[out:json][timeout:180];(
      {coastline_ql}
      {water_ql}
      {forest_ql}
      way["highway"~"motorway|trunk|primary|secondary"]({s},{w},{n},{e});
    );(._;>;);out body;"""
    
    try:
        osm = network.query_overpass(query)
    except Exception as err:
        lib.logger.error(f"   ❌ OSM Query failed: {err}")
        return None

    # --- STEP 2: PROJECTION ---
    node_map_meters = {}
    for el in osm['elements']:
        if el['type'] == 'node':
            gx, gz = lib.project_to_game(el['lat'], el['lon'], origin['lat'], origin['lon'])
            node_map_meters[el['id']] = (gx, gz)

    # Relation Inheritance
    way_inheritance = {}
    for el in osm['elements']:
        if el['type'] == 'relation' and 'members' in el:
            parent_tags = el.get('tags', {})
            if parent_tags.get('natural') == 'water' or parent_tags.get('waterway') == 'riverbank':
                for member in el['members']:
                    if member['type'] == 'way':
                        way_inheritance[member['ref']] = parent_tags

    vectors_m = {
        'coastline': macro_coastline if macro_coastline else [],
        'water_inland': [], 
        'rivers': [],
        'canals': [],
        'streams': [],
        'forest': [],
        'roads': []
    }
    
    # 2a. Parse OSM Data
    for el in osm['elements']:
        if el['type'] != 'way' or 'nodes' not in el: continue
        pts = [node_map_meters[nid] for nid in el['nodes'] if nid in node_map_meters]
        if len(pts) < 2: continue
        
        tags = el.get('tags', {}).copy()
        if el['id'] in way_inheritance:
            tags.update(way_inheritance[el['id']])
        
        # Coastline
        if tags.get('natural') == 'coastline':
            if use_osm_coast:
                vectors_m['coastline'].append(pts)
            continue 

        # Inland Water (OSM Fallback)
        if not use_hydro:
            if tags.get('waterway') == 'riverbank' or tags.get('natural') == 'water':
                vectors_m['water_inland'].append(pts)
            elif tags.get('waterway') == 'river':
                 vectors_m['rivers'].append(pts)
            elif tags.get('waterway') == 'canal':
                 vectors_m['canals'].append(pts)
            elif tags.get('waterway') == 'stream':
                 vectors_m['streams'].append(pts)

        # Land Features (OSM Fallback)
        if not use_landcover:
            if tags.get('landuse') == 'forest' or tags.get('natural') == 'wood':
                vectors_m['forest'].append(pts)
                
        # Roads (Always OSM)
        if 'highway' in tags:
            vectors_m['roads'].append(pts)

    # 2b. Fetch USGS NHD (Hydrography)
    if use_hydro:
        usgs_vectors = fetch_usgs.fetch_nhd_waterways(manifest)
        if usgs_vectors:
            vectors_m['rivers'].extend(usgs_vectors.get('rivers', []))
            vectors_m['water_inland'].extend(usgs_vectors.get('water_inland', []))

    # 2c. Fetch USGS NLCD (Land Cover)
    nlcd_path = None
    if use_landcover:
        nlcd_img = fetch_nlcd.fetch_landcover_image(manifest, FINAL_SIZE)
        if nlcd_img:
            nlcd_path = os.path.join(base_dir, "landcover_global.png")
            nlcd_img.save(nlcd_path)

    # --- STEP 3: COASTLINE TOPOLOGY (Skip if NLCD) ---
    coast_closures_m = []
    coast_debug_pts = []
    mask = None

    if not use_landcover:
        lib.logger.info("   🔧 Analyzing Coastline Topology...")
        coast_closures_m, coast_report, coast_debug_pts = topo.close_coastlines(
            manifest, 
            vectors_m['coastline'], 
            lib.THEATRE_SIZE_M
        )
        with open(os.path.join(base_dir, "topology_report.json"), 'w') as f:
            json.dump(coast_report, f, indent=2)
    else:
        lib.logger.info("   ⏩ NLCD Active: Skipping Coastline Topology & Masking.")

    # --- STEP 4: RIVER TOPOLOGY ---
    # We keep this for river connectivity visual improvements
    lib.logger.info("   🔧 Analyzing River Topology...")
    river_overrides = manifest.get('river_overrides', [])
    major_waterways = vectors_m['rivers'] + vectors_m['canals']
    river_closures_m, river_debug_pts = topo.process_linear_topology(
        major_waterways, 
        river_overrides, 
        lib.THEATRE_SIZE_M
    )

    # --- STEP 5: RASTER PREP ---
    def to_pixels(lines_m):
        lines_px = []
        for line in lines_m:
            px_pts = []
            for gx, gz in line:
                px, py = lib.world_to_pixel(gx, gz, FINAL_SIZE)
                px_pts.append((px, py))
            lines_px.append(px_pts)
        return lines_px

    layers_px = {
        'coastline': to_pixels(vectors_m['coastline']),
        'water_inland': to_pixels(vectors_m['water_inland']),
        'rivers': to_pixels(vectors_m['rivers']),
        'canals': to_pixels(vectors_m['canals']),
        'streams': to_pixels(vectors_m['streams']),
        'forest': to_pixels(vectors_m['forest']),
        'roads': to_pixels(vectors_m['roads'])
    }
    coast_closures_px = to_pixels(coast_closures_m)
    river_closures_px = to_pixels(river_closures_m)

    # --- STEP 6: MASK & DEBUG ---
    show_labels = manifest.get('debug_show_all_labels', False)
    
    if not use_landcover:
        lib.logger.info("   🌊 Generating Ocean Mask (Legacy Vector Mode)...")
        mask = render.generate_flood_mask(
            manifest, 
            layers_px['coastline'], 
            coast_closures_px, 
            FINAL_SIZE
        )
        
        # Only render expensive debug overlay if we did topology
        render.render_debug_overlay(
            layers_px['coastline'], 
            coast_closures_px, 
            coast_debug_pts, 
            FINAL_SIZE, 
            os.path.join(base_dir, "topology_debug.png"),
            show_all_labels=show_labels,
            mask=mask
        )
    
    # Always render river debug as it's lightweight
    render.render_debug_overlay(
        layers_px['rivers'] + layers_px['canals'], 
        river_closures_px, 
        river_debug_pts, 
        FINAL_SIZE, 
        os.path.join(base_dir, "river_topology_debug.png"),
        show_all_labels=show_labels,
        line_color=render.C_RIVER_VEC,
        mask=mask # Might be None
    )
    
    # Final Composition
    lib.logger.info("   🎨 Compositing Final Monolith...")
    layers_px['rivers'].extend(river_closures_px)
    
    height_path = os.path.join(base_dir, "heightmap_global.bin")
    
    out_path = render.composite_monolith(
        manifest,
        mask, # None if NLCD
        layers_px,
        height_path,
        FINAL_SIZE,
        nlcd_path=nlcd_path
    )
    
    lib.logger.info(f"✅ Pipeline Complete. Monolith: {out_path}")
    return out_path