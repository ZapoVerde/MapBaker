"""
@file scripts/baking/visuals.py
@stamp 2026-01-23T20:15:00+08:00
@architectural-role Tile Renderer (Visuals)
@description Generates high-fidelity 'Tactical Chart' textures for individual map tiles.
             Composites:
             1. NLCD Land Cover (Cropped from Global, Color-Coded via Config).
             2. Z18 Hillshade (High-Freq local relief).
             3. Vector Data (Roads/Water re-rasterized for sharpness).
@core-principles
  1. SINGLE TRUTH: Uses scripts/config.py for Palette and NLCD Thresholds.
  2. CONTINUITY: Ensures local tiles match the global map's aesthetic.
  3. SHARPNESS: Re-draws vectors at tile resolution (Z16/Z18) instead of upscaling.
@api-declaration
  - render_tile(tile_bounds, z18_heightmap, vector_data, nlcd_global_img, target_size) -> PIL.Image
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageChops

import sys
import os

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

# --- LIGHTING CONFIG (Local to baking) ---
# Note: We keep Z_EXAGGERATION lower here (4.0) than global (12.0)
# because Z18 data is noisier and we want subtle paper-texture relief,
# not deep topography shadows which hide gameplay info.
AZIMUTH = 315.0
ALTITUDE = 30.0
Z_EXAGGERATION = 4.0 

def _generate_local_hillshade(heightmap_arr, target_size):
    """
    Generates high-frequency hillshade from local Z18 float data.
    Input: Numpy array (Float32).
    """
    # 1. Gradient Calculation
    # We assume 1m grid spacing for Z18 roughly
    scale = 1.0
    grad_y, grad_x = np.gradient(heightmap_arr, scale, scale)
    
    # 2. Shading Logic
    slope = np.pi/2.0 - np.arctan(np.sqrt(grad_x**2 + grad_y**2) * Z_EXAGGERATION)
    aspect = np.arctan2(-grad_y, grad_x)
    az_rad = np.radians(AZIMUTH)
    alt_rad = np.radians(ALTITUDE)
    
    shaded = np.sin(alt_rad) * np.sin(slope) + np.cos(alt_rad) * np.cos(slope) * np.cos(az_rad - aspect)
    
    # Normalize to 0-255
    shaded = (255 * (shaded + 1) / 2).astype(np.uint8)
    
    img = Image.fromarray(shaded, mode='L')
    return img.resize((target_size, target_size), resample=Image.BICUBIC)

def _extract_nlcd_crop(nlcd_global, tile_bounds, global_bounds, target_size):
    """
    Crops the specific sector from the Global NLCD image and processes masks
    using the authoritative thresholds from config.py.
    
    Args:
        nlcd_global (PIL.Image): The full 4096px global NLCD map.
        tile_bounds (tuple): (min_x, min_z, max_x, max_z) of this tile.
        global_bounds (tuple): (min_x, min_z, max_x, max_z) of the theatre.
        target_size (int): Output resolution.
    
    Returns:
        tuple: (forest_mask, farm_mask, urban_mask) as PIL Images (L mode).
    """
    # 1. Calculate Crop Coordinates
    # Theatre-wide norms
    t_min_x, t_min_z, t_max_x, t_max_z = global_bounds
    theatre_w = t_max_x - t_min_x
    theatre_h = t_max_z - t_min_z
    
    # Global Image Size
    gw, gh = nlcd_global.size
    
    # Tile coords
    min_x, min_z, max_x, max_z = tile_bounds
    
    # Normalized coords (0.0 - 1.0)
    # Z grows South (Down), Image Y grows Down. Aligned.
    norm_x1 = (min_x - t_min_x) / theatre_w
    norm_y1 = (min_z - t_min_z) / theatre_h
    norm_x2 = (max_x - t_min_x) / theatre_w
    norm_y2 = (max_z - t_min_z) / theatre_h
    
    # Pixel coords
    px1 = int(norm_x1 * gw)
    py1 = int(norm_y1 * gh)
    px2 = int(norm_x2 * gw)
    py2 = int(norm_y2 * gh)
    
    # Clamp
    px1 = max(0, px1); py1 = max(0, py1)
    px2 = min(gw, px2); py2 = min(gh, py2)
    
    if px2 <= px1 or py2 <= py1:
        return None, None, None
        
    # 2. Crop & Resize
    crop = nlcd_global.crop((px1, py1, px2, py2))
    crop = crop.resize((target_size, target_size), resample=Image.NEAREST)
    
    # 3. Generate Masks (Using Config Thresholds)
    data = np.array(crop.convert('RGB'))
    hsv = cv2.cvtColor(data, cv2.COLOR_RGB2HSV)
    
    # Forest
    thresh_f = config.NLCD_THRESHOLDS['FOREST']
    forest_mask = cv2.inRange(hsv, thresh_f['LOWER'], thresh_f['UPPER'])
    
    # Farm
    thresh_fm = config.NLCD_THRESHOLDS['FARMLAND']
    farm_mask = cv2.inRange(hsv, thresh_fm['LOWER'], thresh_fm['UPPER'])
    
    # Urban (Multi-band)
    thresh_u = config.NLCD_THRESHOLDS['URBAN']
    u1 = cv2.inRange(hsv, thresh_u['LOWER_A'], thresh_u['UPPER_A'])
    u2 = cv2.inRange(hsv, thresh_u['LOWER_B'], thresh_u['UPPER_B'])
    urban_mask = cv2.bitwise_or(u1, u2)
    
    # Denoise
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3,3))
    forest_mask = cv2.morphologyEx(forest_mask, cv2.MORPH_OPEN, kernel)
    farm_mask = cv2.morphologyEx(farm_mask, cv2.MORPH_OPEN, kernel)
    
    return (
        Image.fromarray(forest_mask, mode='L'),
        Image.fromarray(farm_mask, mode='L'),
        Image.fromarray(urban_mask, mode='L')
    )

def render_tile(tile_bounds, z18_heightmap, vector_data, nlcd_global_img, global_bounds, target_size=512):
    """
    Master function to render a single tile texture.
    """
    # 1. Base Canvas (Paper Tan)
    img = Image.new('RGB', (target_size, target_size), config.PALETTE['PAPER_TAN'])
    
    # 2. NLCD Layers (Colors from Config)
    if nlcd_global_img:
        forest, farm, urban = _extract_nlcd_crop(nlcd_global_img, tile_bounds, global_bounds, target_size)
        
        if urban:
            layer = Image.new('RGB', (target_size, target_size), config.PALETTE['URBAN_GREY'])
            img = Image.composite(layer, img, urban)
            
        if farm:
            layer = Image.new('RGB', (target_size, target_size), config.PALETTE['FARMLAND_GOLD'])
            img = Image.composite(layer, img, farm)
            
        if forest:
            layer = Image.new('RGB', (target_size, target_size), config.PALETTE['TACTICAL_GREEN'])
            img = Image.composite(layer, img, forest)

    # 3. Hillshade (Relief)
    if z18_heightmap is not None:
        hs = _generate_local_hillshade(z18_heightmap, target_size)
        hs_rgb = hs.convert('RGB')
        img = ImageChops.multiply(img, hs_rgb)
        
    # 4. Vector Painting (Sharp Lines)
    draw = ImageDraw.Draw(img)
    
    min_x, min_z, max_x, max_z = tile_bounds
    width_m = max_x - min_x
    
    def world_to_px(pts):
        pixels = []
        for gx, gz in pts:
            u = (gx - min_x) / width_m
            v = (gz - min_z) / width_m # Assuming square tile
            px = int(u * target_size)
            py = int(v * target_size)
            pixels.append((px, py))
        return pixels

    # Water Bodies (Future: Pass from fetcher)
    water_polys = vector_data.get('water_inland', []) 
    for pts in water_polys:
         px_pts = world_to_px(pts)
         if len(px_pts) > 2:
             draw.polygon(px_pts, fill=config.PALETTE['WATER_BLUE'])
    
    # Roads
    # We use a fixed width of 4px for local tiles to ensure visibility on mobile.
    # Color is synced with global map.
    for road in vector_data.get('roads', []):
        pts = world_to_px(road['pts'])
        if len(pts) > 1:
            draw.line(pts, fill=config.PALETTE['ROAD_GREY'], width=4)
            
    # 5. Ditch Accentuation (Optional)
    # If ditches are detected in analysis, they can be painted as Ink Black here.
    
    return img