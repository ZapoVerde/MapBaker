"""
@file scripts/foundation/fetch_nlcd.py
@stamp 2026-01-23T16:55:00+08:00
@architectural-role Data Ingestion (USGS NLCD)
@description Fetches raster land cover data from the MRLC NLCD 2021 dataset.
             Used to replace vector-based OSM forests with high-fidelity satellite-derived
             vegetation data (30m resolution).
             Updated with correct MRLC Geoserver WMS Endpoint.
@core-principles
  1. RASTER TRUTH: Uses pixel-based land cover instead of human-drawn polygons for vegetation.
  2. WMS COMPLIANCE: constructs OGC-compliant WMS queries for the MRLC GeoServer.
  3. EXACT ALIGNMENT: Requests data in EPSG:3857 to match the game engine's projection.
@api-declaration
  - fetch_landcover_image(manifest, size) -> PIL.Image | None
@contract
  assertions:
    purity: stateful
    state_ownership: none
    external_io: [https_apis]
"""

import sys
import os
from PIL import Image

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network

# --- CONFIGURATION ---
# MRLC NLCD 2021 WMS Endpoint
# Corrected URL: Must include 'mrlc_display' workspace
NLCD_WMS_URL = "https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms"

def fetch_landcover_image(manifest, size=4096):
    """
    Fetches the NLCD Land Cover raster for the theatre.
    
    Args:
        manifest (dict): Theatre manifest.
        size (int): Texture resolution (usually 4096 for visuals).
        
    Returns:
        PIL.Image: Paletted PNG (uint8) where values correspond to NLCD class codes.
                   Returns None if fetch fails.
    """
    origin = manifest['origin']
    
    # 1. Calculate BBox in Web Mercator (EPSG:3857)
    # Returns (min_mx, min_my, max_mx, max_my)
    bbox = lib.get_mercator_bbox(origin['lat'], origin['lon'], lib.THEATRE_SIZE_M)
    
    lib.logger.info(f"🌲 Fetching USGS NLCD Land Cover ({size}x{size})...")
    
    # 2. Construct WMS Parameters
    # MRLC GeoServer requires standard WMS 1.1.1 or 1.3.0 params
    params = {
        'service': 'WMS',
        'request': 'GetMap',
        'layers': 'NLCD_2021_Land_Cover_L48', # Layer name typically matches the workspace suffix
        'styles': '',
        'format': 'image/png',
        'transparent': 'true',
        'version': '1.1.1',
        'srs': 'EPSG:3857', # Request reprojection to Web Mercator
        'bbox': f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
        'width': str(size),
        'height': str(size)
    }
    
    # 3. Fetch
    img = network.fetch_image(NLCD_WMS_URL, params, timeout=60)
    
    if img:
        lib.logger.info("   ✅ NLCD Raster acquired.")
        return img
    else:
        lib.logger.error("   ❌ Failed to fetch NLCD data.")
        return None
