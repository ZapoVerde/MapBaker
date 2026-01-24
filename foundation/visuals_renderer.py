"""
@file scripts/foundation/visuals_renderer.py
@stamp 2026-01-24T00:20:00+08:00
@architectural-role Business Logic (Rendering)
@description The Painter. Handles PIL/Pillow operations for generating the visual monolith.
             Updated to render NLCD Wetlands as distinct Mud Flats.
@core-principles
  1. SINGLE TRUTH: All colors and logic thresholds are sourced from scripts/config.py.
  2. DATA FUSION: Combines raster land cover (Water/Urban/Farm/Forest/Wetland) with vector waterways.
  3. COMPOSITE INTEGRITY: NLCD Water forms the base water layer; Vectors provide high-res definition.
@api-declaration
  - generate_flood_mask(manifest, original_lines, closed_segments, target_size) -> Image
  - render_debug_overlay(original_lines, closures, debug_points, target_size, output_path, **kwargs) -> Image
  - composite_monolith(manifest, mask, layers, height_path, target_size, nlcd_path) -> str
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
from PIL import Image, ImageDraw, ImageChops, ImageFont

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import config

# --- DEBUG COLORS (Internal) ---
C_OSM = (0, 0, 0)
C_RIVER_VEC = (50, 50, 200)
C_CLOSE = (255, 0, 255)
C_DANG = (255, 0, 0)
C_OK = (0, 200, 0)
C_SEED = (0, 0, 255)

# --- LIGHTING CONFIG (Local to Renderer) ---
AZIMUTH = 315.0
ALTITUDE = 30.0
Z_EXAGGERATION = 12.0 

def generate_hillshade(height_path, target_size):
    """Generates hillshade from binary heightmap."""
    if not os.path.exists(height_path): return None
    
    src_res = config.TEXTURE_SIZE
    with open(height_path, 'rb') as f:
        data = np.frombuffer(f.read(), dtype=np.uint16).reshape((src_res, src_res))
    
    dem = data.astype(np.float32) / 65535.0
    scale = 1.0 
    grad_y, grad_x = np.gradient(dem, scale, scale)
    
    slope = np.pi/2.0 - np.arctan(np.sqrt(grad_x**2 + grad_y**2) * Z_EXAGGERATION)
    aspect = np.arctan2(-grad_y, grad_x)
    az_rad = np.radians(AZIMUTH)
    alt_rad = np.radians(ALTITUDE)
    
    shaded = np.sin(alt_rad) * np.sin(slope) + np.cos(alt_rad) * np.cos(slope) * np.cos(az_rad - aspect)
    shaded = (255 * (shaded + 1) / 2).astype(np.uint8)
    
    img = Image.fromarray(shaded, mode='L')
    return img.resize((target_size, target_size), resample=Image.BICUBIC)

def generate_flood_mask(manifest, original_lines, closed_segments, target_size):
    """Generates a high-precision Water Mask for the ocean."""
    supersample = 2
    work_size = target_size * supersample
    
    mask = Image.new('1', (work_size, work_size), 0)
    draw = ImageDraw.Draw(mask)
    
    def draw_lines(lines, width):
        for pts in lines:
            if len(pts) > 1:
                scaled = [(x * supersample, y * supersample) for x, y in pts]
                draw.line(scaled, fill=1, width=width)

    draw_lines(original_lines, width=2)
    draw_lines(closed_segments, width=2)
            
    seeds = manifest.get('ocean_seeds', [])
    origin = manifest['origin']
    
    filled = False
    for seed in seeds:
        lat, lon = seed['lat'], seed['lon']
        gx, gz = lib.project_to_game(lat, lon, origin['lat'], origin['lon'])
        px, py = lib.world_to_pixel(gx, gz, target_size)
        spx, spy = int(px * supersample), int(py * supersample)
        
        if 0 <= spx < work_size and 0 <= spy < work_size:
            try:
                ImageDraw.floodfill(mask, (spx, spy), 1, thresh=0)
                filled = True
            except Exception:
                pass
                
    if filled:
        return mask.resize((target_size, target_size), resample=Image.NEAREST)
    return None

def render_debug_overlay(original_lines, closures, debug_points, target_size, output_path, 
                         show_all_labels=False, seed_points=None, hide_dots=False, 
                         line_color=C_OSM, mask=None):
    """Saves a High-Res (8K) debug image for topology verification."""
    debug_size = 8192
    scale = debug_size / target_size
    img = Image.new('RGB', (debug_size, debug_size), config.PALETTE['PAPER_TAN'])
    
    if mask:
        scaled_mask = mask.resize((debug_size, debug_size), resample=Image.NEAREST)
        water_fill = Image.new('RGB', (debug_size, debug_size), config.PALETTE['WATER_BLUE'])
        img = Image.composite(water_fill, img, scaled_mask)
        
    draw = ImageDraw.Draw(img)
    font = None
    try:
        font_paths = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Helvetica.ttc", "arial.ttf"]
        for p in font_paths:
            if os.path.exists(p):
                font = ImageFont.truetype(p, 36)
                break
    except Exception: pass
    
    def scale_pts(pts): return [(x * scale, y * scale) for x, y in pts]

    if not hide_dots:
        for dp in debug_points:
            gx, gz = dp['pt']
            px, py = lib.world_to_pixel(gx, gz, target_size)
            sx, sy = px * scale, py * scale
            col = C_DANG if dp['status'] == 'dangling' else C_OK
            draw.ellipse((sx-8, sy-8, sx+8, sy+8), fill=col, outline=(0,0,0), width=1)
            if dp['status'] == 'dangling' or show_all_labels:
                draw.text((sx + 15, sy - 15), dp['id'], fill=(0,0,0), font=font)

    for pts in original_lines:
        if len(pts) > 1: draw.line(scale_pts(pts), fill=line_color, width=2)
    for pts in closures:
        if len(pts) > 1: draw.line(scale_pts(pts), fill=C_CLOSE, width=5)
    if seed_points:
        for sp in seed_points:
            sx, sy = sp['px'] * scale, sp['py'] * scale
            draw.ellipse((sx-20, sy-20, sx+20, sy+20), fill=C_SEED, outline=(255,255,255), width=3)
            
    img.save(output_path)
    return img

def _extract_nlcd_masks(nlcd_path, target_size):
    """
    Analyzes NLCD image to produce separate masks using Config Thresholds.
    Returns: (forest, farm, urban, water, wetland)
    """
    if not nlcd_path or not os.path.exists(nlcd_path):
        return None, None, None, None, None
    
    with Image.open(nlcd_path) as img:
        img = img.convert('RGB').resize((target_size, target_size), resample=Image.NEAREST)
        data = np.array(img)
        
        # Convert RGB to HSV
        hsv = cv2.cvtColor(data, cv2.COLOR_RGB2HSV)
        
        # 1. Forest
        thresh_f = config.NLCD_THRESHOLDS['FOREST']
        forest_mask = cv2.inRange(hsv, thresh_f['LOWER'], thresh_f['UPPER'])
        
        # 2. Farmland
        thresh_fm = config.NLCD_THRESHOLDS['FARMLAND']
        farm_mask = cv2.inRange(hsv, thresh_fm['LOWER'], thresh_fm['UPPER'])
        
        # 3. Urban
        thresh_u = config.NLCD_THRESHOLDS['URBAN']
        u1 = cv2.inRange(hsv, thresh_u['LOWER_A'], thresh_u['UPPER_A'])
        u2 = cv2.inRange(hsv, thresh_u['LOWER_B'], thresh_u['UPPER_B'])
        urban_mask = cv2.bitwise_or(u1, u2)

        # 4. Water (Blue)
        thresh_w = config.NLCD_THRESHOLDS['WATER']
        water_mask = cv2.inRange(hsv, thresh_w['LOWER'], thresh_w['UPPER'])

        # 5. Wetland (Cyan/Teal)
        thresh_wl = config.NLCD_THRESHOLDS['WETLAND']
        wetland_mask = cv2.inRange(hsv, thresh_wl['LOWER'], thresh_wl['UPPER'])
        
        # Cleaning
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3,3))
        forest_mask = cv2.morphologyEx(forest_mask, cv2.MORPH_OPEN, kernel)
        farm_mask = cv2.morphologyEx(farm_mask, cv2.MORPH_OPEN, kernel)
        water_mask = cv2.morphologyEx(water_mask, cv2.MORPH_OPEN, kernel)
        wetland_mask = cv2.morphologyEx(wetland_mask, cv2.MORPH_OPEN, kernel)
        
        return (
            Image.fromarray(forest_mask, mode='L'),
            Image.fromarray(farm_mask, mode='L'),
            Image.fromarray(urban_mask, mode='L'),
            Image.fromarray(water_mask, mode='L'),
            Image.fromarray(wetland_mask, mode='L')
        )

def composite_monolith(manifest, mask, layers, height_path, target_size, nlcd_path=None):
    """
    Assembles the final image using the painter's algorithm.
    """
    master = Image.new('RGB', (target_size, target_size), config.PALETTE['PAPER_TAN'])
    
    # 1. Apply NLCD Raster Layers
    if nlcd_path:
        forest, farm, urban, water, wetland = _extract_nlcd_masks(nlcd_path, target_size)
        
        # Water
        if water:
            water_layer = Image.new('RGB', (target_size, target_size), config.PALETTE['WATER_BLUE'])
            master = Image.composite(water_layer, master, water)

        # Wetland (Mud Flats) - Sits atop water if there's overlap, but usually distinct
        if wetland:
            mud_layer = Image.new('RGB', (target_size, target_size), config.PALETTE['MUD_BROWN'])
            master = Image.composite(mud_layer, master, wetland)

        # Urban
        if urban:
            urban_layer = Image.new('RGB', (target_size, target_size), config.PALETTE['URBAN_GREY'])
            master = Image.composite(urban_layer, master, urban)
            
        # Farmland
        if farm:
            farm_layer = Image.new('RGB', (target_size, target_size), config.PALETTE['FARMLAND_GOLD'])
            master = Image.composite(farm_layer, master, farm)
            
        # Forest
        if forest:
            forest_layer = Image.new('RGB', (target_size, target_size), config.PALETTE['TACTICAL_GREEN'])
            master = Image.composite(forest_layer, master, forest)
            
        lib.logger.info("      🌿 Applied NLCD Multi-Class Layers (Water/Mud/Forest/Urban/Farm)")
    
    # 2. Apply Vector Ocean Mask (Legacy/Manual Override)
    if mask:
        water_layer = Image.new('RGB', (target_size, target_size), config.PALETTE['WATER_BLUE'])
        master = Image.composite(water_layer, master, mask)

    # 3. OSM Forests
    draw = ImageDraw.Draw(master)
    for pts in layers.get('forest', []):
        if len(pts) > 2: 
            draw.polygon(pts, fill=config.PALETTE['TACTICAL_GREEN'])

    # 4. Hillshading
    hs = generate_hillshade(height_path, target_size)
    if hs:
        hs_rgb = hs.convert('RGB')
        master = ImageChops.multiply(master, hs_rgb)

    draw = ImageDraw.Draw(master)

    # 5. Inland Water Vectors
    if 'water_inland' in layers:
        col = config.VISUAL_STYLES['water']['default']['color']
        for pts in layers['water_inland']:
            if len(pts) > 2:
                if pts[0] == pts[-1]:
                    draw.polygon(pts, fill=col)
                else:
                    draw.line(pts, fill=col, width=2)

    # 6. Waterway Lines
    water_map = {'rivers': 'river', 'canals': 'canal', 'streams': 'stream'}
    for layer_key, style_key in water_map.items():
        if layer_key in layers:
            style = config.VISUAL_STYLES['water'].get(style_key, config.VISUAL_STYLES['water']['default'])
            for pts in layers[layer_key]:
                if len(pts) > 1:
                    draw.line(pts, fill=style['color'], width=style['width'])

    # 7. Roads
    road_style = config.VISUAL_STYLES['road']['default']
    for pts in layers.get('roads', []):
        draw.line(pts, fill=road_style['color'], width=road_style['width'])
        
    out_path = os.path.join(manifest['base_path'], "monolith_raw.png")
    master.save(out_path)
    return out_path