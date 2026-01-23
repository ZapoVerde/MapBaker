"""
@file scripts/foundation/physics.py
@stamp 2025-12-29T16:53:00+08:00
@architectural-role Business Logic
@description Handles the acquisition of the 'Level 0' Physics Heightmap.
             Fetches 32-bit float elevation data, normalizes it to 16-bit integer
             range, and saves as a raw binary blob.
@core-principles
  1. MUST utilize 32-bit floating point source data to avoid stepping artifacts.
  2. MUST normalize elevation values from 0..MAX_HEIGHT to 16-bit integers.
  3. OWNS the creation of the 'heightmap_global.bin' binary artifact.
@api-declaration
  - generate_physics_map(manifest: dict) -> str | None
@contract
  assertions:
    purity: mutates
    state_ownership: none
    external_io: https_apis
"""

import os
import sys
import numpy as np

# Ensure pipeline imports (assuming running from root or scripts/)
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import network
import config

# --- CONSTANTS ---
USGS_HEIGHT_URL = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"

def generate_physics_map(manifest):
    """
    Downloads and processes the global heightmap.
    
    Args:
        manifest (dict): Loaded theatre manifest.
    
    Returns:
        str: Path to the generated 'heightmap_global.bin', or None on failure.
    """
    tid = manifest['id']
    base_dir = manifest['base_path']
    origin = manifest['origin']
    
    # Physics Resolution (Global L0 Map)
    res = config.TEXTURE_SIZE 
    max_alt = config.MAX_ENGINE_HEIGHT

    lib.logger.info(f"🏔️  Fetching 16-bit Global Relief Model for {tid}...")
    
    # 1. Calculate Bounds
    # Returns (min_mx, min_my, max_mx, max_my)
    bbox = lib.get_mercator_bbox(origin['lat'], origin['lon'])
    
    # 2. API Parameters
    # Request 32-bit Float TIFF for maximum precision before normalization
    params = {
        'bbox': f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
        'bboxSR': '3857', 
        'imageSR': '3857',
        'size': f"{res},{res}", 
        'format': 'tiff', 
        'pixelType': 'F32', 
        'f': 'image'
    }
    
    # USE NEW NETWORK MODULE
    img = network.fetch_image(USGS_HEIGHT_URL, params)
    
    if img:
        # 3. Process Data
        # Convert PIL Image to Numpy Array
        data = np.array(img).astype(np.float32)
        
        # Clip to valid range and handle NaNs (voids)
        # We treat negative elevation (below sea level) as 0 for this engine
        data = np.nan_to_num(data, nan=0.0)
        data = np.clip(data, 0, max_alt)
        
        # Linear scaling: 0m -> 0, MAX -> 65535
        # This maximizes the utility of the 16-bit range
        data_16 = (data / max_alt * 65535.0).astype(np.uint16)
        
        # 4. Save Binary
        output_path = os.path.join(base_dir, "heightmap_global.bin")
        
        # Write raw bytes (Little Endian by default on x86/ARM)
        with open(output_path, 'wb') as f:
            f.write(data_16.tobytes())
            
        lib.logger.info(f"   ✅ 16-bit Global Relief saved: {output_path}")
        return output_path
        
    else:
        lib.logger.error("   ❌ Failed to fetch elevation data.")
        return None