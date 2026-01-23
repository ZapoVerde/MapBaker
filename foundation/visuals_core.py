"""
@file scripts/foundation/visuals_core.py
@stamp 2026-01-23T11:01:00+08:00
@architectural-role Business Logic (Orchestrator)
@description The Master Visuals Controller. Replaces the legacy visuals.py.
             Coordinates the pipeline:
             1. Ingest (OSM via Network)
             2. Topology Analysis (via visuals_topology)
             3. Rendering (via visuals_renderer)
             4. Reporting (JSON logs)
@core-principles
  1. SEPARATION OF CONCERNS: Math (Topology) is separate from Pixels (Renderer).
  2. OBSERVABILITY: Saves 'topology_report.json' and 'topology_debug.png' for verification.
  3. ROBUSTNESS: Handles projection logic centrally before passing data to sub-modules.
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

# --- CONSTANTS ---
FINAL_SIZE = config.VISUAL_TEXTURE_SIZE # 4096px

def generate_visual_monolith(manifest):
    """
    Orchestrates the generation of the Level 0 Visual Assets.
    """
    tid = manifest['id']
    base_dir = manifest['base_path']
    origin = manifest['origin']
    
    lib.logger.info(f"🎨 Visual Pipeline Started for '{tid}'")

    # --- STEP 1: INGEST ---
    s, w, n, e = lib.get_latlon_bbox(origin['lat'], origin['lon'])
    
    query = f"""[out:json][timeout:180];(
      way["natural"="coastline"]({s},{w},{n},{e});
      way["waterway"~"river|stream|canal"]({s},{w},{n},{e});
      way["natural"~"water|wood|scrub"]({s},{w},{n},{e});
      way["landuse"~"forest|orchard"]({s},{w},{n},{e});
      way["highway"~"motorway|trunk|primary|secondary"]({s},{w},{n},{e});
    );(._;>;);out body;"""
    
    try:
        osm = network.query_overpass(query)
    except Exception as err:
        lib.logger.error(f"   ❌ OSM Query failed: {err}")
        return None

    # --- STEP 2: PROJECTION (Lat/Lon -> Game Meters) ---
    # We map Node ID -> (GameX, GameZ)
    node_map_meters = {}
    
    for el in osm['elements']:
        if el['type'] == 'node':
            gx, gz = lib.project_to_game(el['lat'], el['lon'], origin['lat'], origin['lon'])
            node_map_meters[el['id']] = (gx, gz)

    # Segregate Vectors (in Meters)
    vectors_m = {
        'coastline': [],
        'water_inland': [],
        'forest': [],
        'roads': []
    }
    
    for el in osm['elements']:
        if el['type'] != 'way' or 'nodes' not in el: continue
        pts = [node_map_meters[nid] for nid in el['nodes'] if nid in node_map_meters]
        if len(pts) < 2: continue
        tags = el.get('tags', {})
        
        if tags.get('natural') == 'coastline':
            vectors_m['coastline'].append(pts)
        elif tags.get('natural') == 'water' or tags.get('waterway'):
            vectors_m['water_inland'].append(pts)
        elif tags.get('landuse') == 'forest' or tags.get('natural') == 'wood':
            vectors_m['forest'].append(pts)
        elif 'highway' in tags:
            vectors_m['roads'].append(pts)

    # --- STEP 3: TOPOLOGY ANALYSIS ---
    lib.logger.info("   🔧 Analyzing Coastline Topology...")
    
    # Analyze and Close Coastlines
    # Input: Game Meters. Output: Game Meters.
    closed_segments_m, report, debug_points = topo.close_coastlines(
        manifest, 
        vectors_m['coastline'], 
        lib.THEATRE_SIZE_M
    )
    
    # Save Report
    report_path = os.path.join(base_dir, "topology_report.json")
    with open(report_path, 'w') as f:
        json.dump(report, f, indent=2)
    lib.logger.info(f"      Report saved: {report_path}")

    # --- STEP 4: RASTER PREP (Meters -> Pixels) ---
    # We need to convert vector geometry to pixels for the renderer
    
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
        'forest': to_pixels(vectors_m['forest']),
        'roads': to_pixels(vectors_m['roads'])
    }
    
    closures_px = to_pixels(closed_segments_m)

    # --- STEP 5: RENDERING ---
    
    # A. Debug Overlay (High Res 8K)
    # Check config for label display preference (default False)
    show_labels = manifest.get('debug_show_all_labels', False)
    
    debug_path = os.path.join(base_dir, "topology_debug.png")
    render.render_debug_overlay(
        layers_px['coastline'], 
        closures_px, 
        debug_points, 
        FINAL_SIZE, 
        debug_path,
        show_all_labels=show_labels
    )
    lib.logger.info(f"      Debug map saved: {debug_path}")
    
    # B. Flood Mask
    lib.logger.info("   🌊 Generating Ocean Mask...")
    mask = render.generate_flood_mask(
        manifest, 
        layers_px['coastline'], 
        closures_px, 
        FINAL_SIZE
    )
    
    # C. Final Composite
    lib.logger.info("   🎨 Compositing Final Monolith...")
    height_path = os.path.join(base_dir, "heightmap_global.bin")
    
    out_path = render.composite_monolith(
        manifest,
        mask,
        layers_px,
        height_path,
        FINAL_SIZE
    )
    
    lib.logger.info(f"✅ Pipeline Complete. Monolith: {out_path}")
    return out_path