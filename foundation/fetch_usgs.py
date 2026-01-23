"""
@file scripts/foundation/fetch_usgs.py
@stamp 2026-01-23T16:55:00+08:00
@architectural-role Data Ingestion (USGS NHD)
@description Fetches authoritative US waterway vectors (NHDPlus High Resolution)
             via the USGS ArcGIS REST API.
             Parses Flowlines (Streams) and Waterbodies (Lakes) into Game Space vectors.
             Updated Layer IDs to match NHDPlus HR MapServer spec.
@core-principles
  1. AUTHORITATIVE SOURCE: Prefers USGS NHD over OSM for US territories due to topological consistency.
  2. DIRECT PROJECTION: Transforms raw Mercator (EPSG:3857) coordinates directly to Game Space.
  3. TYPE SEPARATION: Distinctly handles Flowlines (Lines) and Waterbodies (Polygons).
@api-declaration
  - fetch_nhd_waterways(manifest) -> dict
@contract
  assertions:
    purity: stateful
    state_ownership: none
    external_io: [https_apis]
"""

import sys
import os

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network

# --- CONFIGURATION ---
# USGS NHDPlus High Resolution MapServer
NHD_URL = "https://hydro.nationalmap.gov/arcgis/rest/services/NHDPlus_HR/MapServer"

# Layer IDs (Corrected for NHDPlus HR)
# 2 = NHDPoint (Springs/Wells) - Incorrect for streams
# 3 = NetworkNHDFlowline (Connected Stream Network) - Correct
LAYER_FLOWLINE = 3   
LAYER_WATERBODY = 9  # NHDWaterbody (Lakes/Ponds/Wide Rivers)

def fetch_nhd_waterways(manifest):
    """
    Queries the USGS National Hydrography Dataset for high-resolution vector data.
    
    Args:
        manifest (dict): The theatre manifest containing origin and projection data.
        
    Returns:
        dict: A dictionary of vectors compatible with the Visuals Pipeline:
              {
                  'rivers': [[(x,z)...], ...],
                  'water_inland': [[(x,z)...], ...]
              }
    """
    origin = manifest['origin']
    
    # 1. Calculate BBox in Web Mercator (EPSG:3857)
    bbox = lib.get_mercator_bbox(origin['lat'], origin['lon'], lib.THEATRE_SIZE_M)
    
    lib.logger.info(f"🦅 Fetching USGS NHD Vectors for '{manifest['name']}'...")
    
    vectors_m = {
        'water_inland': [], # Polygons (Lakes/Wide Rivers)
        'rivers': [],       # Flowlines (Streams)
    }

    # Pre-calculate projection constants
    omx, omy = lib.latlon_to_mercator(origin['lat'], origin['lon'])
    cos_lat = manifest['projection']['cosLat']

    def transform_coords(coords_list):
        """Helper to transform [(mx, my)...] to [(gx, gz)...]"""
        pts = []
        for mx, my in coords_list:
            gx = (mx - omx) * cos_lat
            gz = -(my - omy) * cos_lat # Z is South, Mercator Y is North
            pts.append((gx, gz))
        return pts

    # --- Fetch Flowlines (Rivers/Streams) ---
    lib.logger.info(f"   Dataset: NetworkNHDFlowline (Layer {LAYER_FLOWLINE})")
    flow_data = network.query_arcgis_vectors(NHD_URL, LAYER_FLOWLINE, bbox)
    
    if flow_data and 'features' in flow_data:
        count = 0
        for feature in flow_data['features']:
            geom = feature['geometry']
            
            if geom['type'] == 'LineString':
                pts = transform_coords(geom['coordinates'])
                vectors_m['rivers'].append(pts)
                count += 1
            elif geom['type'] == 'MultiLineString':
                for segment in geom['coordinates']:
                    pts = transform_coords(segment)
                    vectors_m['rivers'].append(pts)
                    count += 1
        lib.logger.info(f"      Parsed {count} flowline segments.")
    else:
        lib.logger.warning("      No flowline data returned.")

    # --- Fetch Waterbodies (Lakes/Ponds) ---
    lib.logger.info(f"   Dataset: NHDWaterbody (Layer {LAYER_WATERBODY})")
    body_data = network.query_arcgis_vectors(NHD_URL, LAYER_WATERBODY, bbox)
    
    if body_data and 'features' in body_data:
        count = 0
        for feature in body_data['features']:
            geom = feature['geometry']
            
            # Normalize to list of Polygons (which are lists of rings)
            polys = []
            if geom['type'] == 'Polygon':
                polys.append(geom['coordinates'])
            elif geom['type'] == 'MultiPolygon':
                polys.extend(geom['coordinates'])
            
            for rings in polys:
                # GeoJSON Polygons are list of rings.
                # Ring[0] is the exterior boundary.
                if len(rings) > 0:
                    exterior = rings[0]
                    pts = transform_coords(exterior)
                    vectors_m['water_inland'].append(pts)
                    count += 1
                    
        lib.logger.info(f"      Parsed {count} waterbodies.")

    return vectors_m