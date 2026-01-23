"""
@file scripts/baking/analysis.py
@stamp 2025-12-29T17:15:00+08:00
@architectural-role Business Logic (Transient Factory)
@description The 'Heavy Lifter' of the pipeline. 
             1. Fetches high-resolution (Z18/0.6m) height data for specific sectors on-demand.
             2. Performs computer vision analysis to detect micro-terrain (Ditches, Ridges).
             3. Generates the 'Transient' Float32 buffers used for baking Physics and Visuals.
@core-principles
  1. TRANSIENT DATA: The high-res arrays are massive. They are generated, processed, and discarded per sector.
  2. JUST-IN-TIME: We do not download 100km of Lidar at once. We fetch small chunks as needed.
  3. ANALYSIS OVER ART: This module produces DATA (masks, graphs), not pictures.
@api-declaration
  - fetch_transient_sector(manifest, bounds) -> numpy.ndarray
  - detect_micro_terrain(heightmap_z18) -> dict (masks)
@contract
  assertions:
    purity: stateful
    state_ownership: [memory_buffers]
    external_io: [https_apis]
"""

import numpy as np
import cv2
import sys
import os

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network
import config

# --- TUNING ---
# Z18 Resolution: ~0.6m per pixel.
# USGS Request: We ask for exactly this resolution to get 1:1 pixel mapping.
METERS_PER_PIXEL_Z18 = 0.6 

# Ditch Detection
DITCH_THRESHOLD = 0.8  # Meters depth to qualify as a ditch
RIDGE_THRESHOLD = 1.2  # Meters height to qualify as a berm/hedgerow

def fetch_transient_sector(manifest, bounds):
    """
    Fetches a high-resolution (Z18) heightmap for a specific bounding box.
    Returns a Float32 Numpy Array (Height in Meters).
    
    Args:
        manifest (dict): Theatre manifest.
        bounds (tuple): (min_x, min_z, max_x, max_z) in Game Meters.
        
    Returns:
        numpy.ndarray: 2D Float32 array of elevation values.
    """
    origin = manifest['origin']
    
    # 1. Convert Game Bounds -> Lat/Lon
    # We need to inverse project to get the bbox for USGS
    # Game X = (Mx - Omx) * scale  ->  Mx = (GameX / scale) + Omx
    # Game Z = -(My - Omy) * scale ->  My = Omy - (GameZ / scale)
    
    cx, cy = lib.latlon_to_mercator(origin['lat'], origin['lon'])
    cos_lat = manifest['projection']['cosLat']
    
    def game_to_mercator(gx, gz):
        mx = (gx / cos_lat) + cx
        my = cy - (gz / cos_lat)
        return mx, my

    min_x, min_z, max_x, max_z = bounds
    min_mx, min_my = game_to_mercator(min_x, max_z) # Z grows South (Down), so MaxZ is Min Mercator Y
    max_mx, max_my = game_to_mercator(max_x, min_z)
    
    # 2. Calculate Dimensions
    # We want Z18 resolution (0.6m)
    width_m = max_x - min_x
    height_m = max_z - min_z
    
    px_w = int(width_m / METERS_PER_PIXEL_Z18)
    px_h = int(height_m / METERS_PER_PIXEL_Z18)
    
    # 3. Fetch from USGS
    # We use the same Elevation endpoint as Foundation, but requesting specific bbox and higher res.
    url = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
    
    params = {
        'bbox': f"{min_mx},{min_my},{max_mx},{max_my}",
        'bboxSR': '3857', 
        'imageSR': '3857',
        'size': f"{px_w},{px_h}", 
        'format': 'tiff', 
        'pixelType': 'F32', 
        'f': 'image'
    }
    
    lib.logger.info(f"   🤏 Fetching Transient Z18 Sector ({px_w}x{px_h} px)...")
    
    # USE NEW NETWORK MODULE
    img = network.fetch_image(url, params)
    
    if img:
        # Convert to Numpy Float32
        data = np.array(img).astype(np.float32)
        # Handle voids (Ocean often returns -3.4e38 or similar garbage in TIFFs)
        data = np.nan_to_num(data, nan=0.0)
        # Clamp negative values (Sea Level) to 0
        data = np.maximum(data, 0.0)
        return data
    else:
        lib.logger.warning("   ⚠️ Failed to fetch transient sector. Returning flat plane.")
        return np.zeros((px_h, px_w), dtype=np.float32)

def detect_micro_terrain(heightmap):
    """
    Analyzes a Z18 heightmap to find linear tactical features.
    
    Args:
        heightmap (numpy.ndarray): Float32 elevation array.
        
    Returns:
        dict: {
            'ditches': numpy.ndarray (uint8 mask),
            'ridges': numpy.ndarray (uint8 mask)
        }
    """
    # 1. High-Pass Filter (The "Relief" Extractor)
    # We smooth the terrain to get the "Macro" shape, then subtract it from original
    # to get the "Micro" details.
    
    # Kernel size ~5 meters (at 0.6m/px -> ~9px)
    kernel_size = 9
    blurred = cv2.GaussianBlur(heightmap, (kernel_size, kernel_size), 0)
    
    # Detail = Original - Macro
    # Positive values = Bumps (Ridges/Bushes/Houses)
    # Negative values = Holes (Ditches/Craters)
    detail = heightmap - blurred
    
    # 2. Ditch Detection (Negative Detail)
    # We look for linear depressions deeper than threshold
    ditch_mask = np.zeros_like(detail, dtype=np.uint8)
    ditch_mask[detail < -DITCH_THRESHOLD] = 255
    
    # Clean up noise (Morphological Opening)
    # Removes single pixel holes, keeps lines
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3,3))
    ditch_mask = cv2.morphologyEx(ditch_mask, cv2.MORPH_OPEN, kernel)
    
    # 3. Ridge Detection (Positive Detail)
    # We look for linear elevations
    ridge_mask = np.zeros_like(detail, dtype=np.uint8)
    ridge_mask[detail > RIDGE_THRESHOLD] = 255
    ridge_mask = cv2.morphologyEx(ridge_mask, cv2.MORPH_OPEN, kernel)
    
    return {
        'ditches': ditch_mask,
        'ridges': ridge_mask,
        'detail_map': detail # Useful for debugging visuals
    }