"""
@file scripts/foundation/visuals_renderer.py
@stamp 2026-01-23T17:30:00+08:00
@architectural-role Business Logic (Rendering)
@description The Painter. Handles PIL/Pillow operations for generating the visual monolith.
             Updated to support Multi-Class NLCD Visuals:
             - Forest (Green): Rendered as Tactical Green.
             - Farmland (Yellow/Orange): Rendered as Light Gold.
             - Urban (Red/Pink): Rendered as Slate Grey.
@core-principles
  1. DATA FUSION: Combines raster land cover with vector waterways and roads.
  2. DRAMATIC TOPOGRAPHY: Uses high Z-exaggeration and low sun angles.
  3. COMPOSITE INTEGRITY: Orchestrates layers to ensure water is correctly masked by land.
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

# --- PALETTE ---
COLOR_PAPER_TAN = (224, 216, 200) # Base Ground
COLOR_TACTICAL_GREEN = (70, 100, 70) # Darker Forest for contrast
COLOR_FARMLAND_GOLD = (210, 195, 140) # Dry/Crops look
COLOR_URBAN_GREY = (140, 140, 150) # Concrete/Asphalt
COLOR_WATER_BLUE = (141, 168, 196) 
COLOR_ROAD_GREY = (80, 80, 80)

# DEBUG COLORS
C_OSM = (0, 0, 0)
C_RIVER_VEC = (50, 50, 200)
C_CLOSE = (255, 0, 255)
C_DANG = (255, 0, 0)
C_OK = (0, 200, 0)
C_SEED = (0, 0, 255)

# Lighting Config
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
    img = Image.new('RGB', (debug_size, debug_size), COLOR_PAPER_TAN)
    if mask:
        scaled_mask = mask.resize((debug_size, debug_size), resample=Image.NEAREST)
        water_fill = Image.new('RGB', (debug_size, debug_size), COLOR_WATER_BLUE)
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
    Analyzes NLCD image to produce separate masks for Forest, Farmland, and Urban.
    Returns: (forest_mask, farm_mask, urban_mask)
    """
    if not nlcd_path or not os.path.exists(nlcd_path):
        return None, None, None
    
    with Image.open(nlcd_path) as img:
        img = img.convert('RGB').resize((target_size, target_size), resample=Image.NEAREST)
        data = np.array(img)
        
        # Convert RGB to HSV
        # Hue ranges (OpenCV 0-179):
        # Red/Pink (Urban): 0-10, 150-180
        # Yellow/Orange (Farm): 15-45
        # Green (Forest): 50-140
        hsv = cv2.cvtColor(data, cv2.COLOR_RGB2HSV)
        
        # 1. Forest Mask (Strict Green)
        # Raising lower bound to 60 to avoid yellow/pasture
        forest_lower = np.array([60, 20, 20])
        forest_upper = np.array([140, 255, 255])
        forest_mask = cv2.inRange(hsv, forest_lower, forest_upper)
        
        # 2. Farmland Mask (Yellow/Orange)
        # NLCD Pasture (81) and Crops (82)
        farm_lower = np.array([15, 20, 20])
        farm_upper = np.array([55, 255, 255])
        farm_mask = cv2.inRange(hsv, farm_lower, farm_upper)
        
        # 3. Urban Mask (Red/Pink/Purple)
        # NLCD Developed (21-24)
        urban_lower1 = np.array([0, 10, 20])
        urban_upper1 = np.array([10, 255, 255])
        urban_mask1 = cv2.inRange(hsv, urban_lower1, urban_upper1)
        
        urban_lower2 = np.array([150, 10, 20])
        urban_upper2 = np.array([179, 255, 255])
        urban_mask2 = cv2.inRange(hsv, urban_lower2, urban_upper2)
        
        urban_mask = cv2.bitwise_or(urban_mask1, urban_mask2)
        
        # Cleaning
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3,3))
        forest_mask = cv2.morphologyEx(forest_mask, cv2.MORPH_OPEN, kernel)
        farm_mask = cv2.morphologyEx(farm_mask, cv2.MORPH_OPEN, kernel)
        
        return (
            Image.fromarray(forest_mask, mode='L'),
            Image.fromarray(farm_mask, mode='L'),
            Image.fromarray(urban_mask, mode='L')
        )

def composite_monolith(manifest, mask, layers, height_path, target_size, nlcd_path=None):
    """
    Assembles the final image using the painter's algorithm.
    Order: Land -> Urban -> Farmland -> NLCD Vegetation -> Forests (OSM) -> Hillshade -> Water -> Roads.
    """
    master = Image.new('RGB', (target_size, target_size), COLOR_PAPER_TAN)
    
    if nlcd_path:
        forest_mask, farm_mask, urban_mask = _extract_nlcd_masks(nlcd_path, target_size)
        
        # 1. Urban Layer
        if urban_mask:
            urban_layer = Image.new('RGB', (target_size, target_size), COLOR_URBAN_GREY)
            master = Image.composite(urban_layer, master, urban_mask)
            
        # 2. Farmland Layer
        if farm_mask:
            farm_layer = Image.new('RGB', (target_size, target_size), COLOR_FARMLAND_GOLD)
            master = Image.composite(farm_layer, master, farm_mask)
            
        # 3. Forest Layer
        if forest_mask:
            forest_layer = Image.new('RGB', (target_size, target_size), COLOR_TACTICAL_GREEN)
            master = Image.composite(forest_layer, master, forest_mask)
            lib.logger.info("      🌿 Applied NLCD Multi-Class Layers")
    
    # 4. OSM Forests (Fallback / Supplemental)
    draw = ImageDraw.Draw(master)
    for pts in layers.get('forest', []):
        if len(pts) > 2: 
            draw.polygon(pts, fill=COLOR_TACTICAL_GREEN)

    # 5. Hillshading (Applied via Multiply to darken land and trees)
    hs = generate_hillshade(height_path, target_size)
    if hs:
        hs_rgb = hs.convert('RGB')
        master = ImageChops.multiply(master, hs_rgb)

    # 6. Ocean Composite (Masked)
    if mask:
        water_layer = Image.new('RGB', (target_size, target_size), COLOR_WATER_BLUE)
        master = Image.composite(water_layer, master, mask)
        
    draw = ImageDraw.Draw(master)

    # 7. Inland Water (Polygons / Lakes)
    if 'water_inland' in layers:
        for pts in layers['water_inland']:
            if len(pts) > 2:
                if pts[0] == pts[-1]:
                    draw.polygon(pts, fill=COLOR_WATER_BLUE)
                else:
                    draw.line(pts, fill=COLOR_WATER_BLUE, width=2)

    # 8. Waterways
    if 'rivers' in layers:
        for pts in layers['rivers']:
            if len(pts) > 1: draw.line(pts, fill=COLOR_WATER_BLUE, width=4)
    if 'canals' in layers:
        for pts in layers['canals']:
            if len(pts) > 1: draw.line(pts, fill=COLOR_WATER_BLUE, width=2)
    if 'streams' in layers:
        for pts in layers['streams']:
            if len(pts) > 1: draw.line(pts, fill=COLOR_WATER_BLUE, width=1)

    # 9. Roads
    for pts in layers.get('roads', []):
        draw.line(pts, fill=COLOR_ROAD_GREY, width=2)
        
    out_path = os.path.join(manifest['base_path'], "monolith_raw.png")
    master.save(out_path)
    return out_path
