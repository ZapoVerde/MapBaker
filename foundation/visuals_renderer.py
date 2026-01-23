"""
@file scripts/foundation/visuals_renderer.py
@stamp 2026-01-23T091500+08:00
@architectural-role Business Logic (Rendering)
@description The Painter. Handles PIL/Pillow operations for generating the visual monolith.
             Updated to include blue ocean seed visualization and a "clean" mode for 
             leak detection in the coastline topology.
@core-principles
  1. PRECISION: Uses single-pixel barriers (supersampled) to minimize detail loss.
  2. OBSERVABILITY: Renders text labels with collision avoidance to prevent overlapping.
  3. COMPOSITING: Cleanly separates the 'Logic Mask' (Ocean) from the 'Art Layers'.
@api-declaration
  - generate_flood_mask(manifest, original_lines, closed_segments, target_size) -> Image
  - render_debug_overlay(original_lines, closures, debug_points, target_size, output_path, **kwargs) -> Image
  - composite_monolith(manifest, mask, layers, height_path, target_size) -> str
@contract
  assertions:
    purity: mutates
    state_ownership: none
    external_io: [file_read, file_write]
"""

import os
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageChops, ImageFont

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theatre_lib as lib
import config

# --- PALETTE ---
COLOR_PAPER_TAN = (224, 216, 200) # #E0D8C8
COLOR_TACTICAL_GREEN = (93, 126, 96) # #5D7E60
COLOR_WATER_BLUE = (141, 168, 196) # #8DA8C4
COLOR_ROAD_GREY = (80, 80, 80)

# DEBUG COLORS
C_OSM = (0, 0, 0)
C_CLOSE = (255, 0, 255)  # Magenta for closures
C_DANG = (255, 0, 0)     # Red for dangling
C_OK = (0, 200, 0)       # Green for closed
C_SEED = (0, 0, 255)     # Blue for ocean seeds

# Lighting Config
AZIMUTH = 315.0
ALTITUDE = 45.0
Z_EXAGGERATION = 5.0 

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
    """
    Generates a high-precision Water Mask.
    Uses 2x Supersampling + 1px Lines (Effective 0.5px barrier)
    """
    supersample = 2
    work_size = target_size * supersample
    
    # 1. Create Barrier Surface (Black)
    mask = Image.new('1', (work_size, work_size), 0)
    draw = ImageDraw.Draw(mask)
    
    def draw_lines(lines, width):
        for pts in lines:
            if len(pts) > 1:
                scaled = [(x * supersample, y * supersample) for x, y in pts]
                draw.line(scaled, fill=1, width=width)

    # 2. Draw Barriers
    draw_lines(original_lines, width=2)
    draw_lines(closed_segments, width=2)
            
    # 3. Flood Fill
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
                         show_all_labels=False, seed_points=None, hide_dots=False):
    """
    Saves a High-Res (8K) debug image with TEXT LABELS.
    Updated to highlight Ocean Seeds in BLUE and optionally hide topological dots.
    """
    debug_size = 8192
    scale = debug_size / target_size
    
    img = Image.new('RGB', (debug_size, debug_size), COLOR_PAPER_TAN)
    draw = ImageDraw.Draw(img)
    
    # Font Logic
    font = None
    font_size = 32
    try:
        font_paths = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "arial.ttf"
        ]
        for p in font_paths:
            if os.path.exists(p):
                font = ImageFont.truetype(p, font_size)
                break
    except Exception:
        pass
    
    def scale_pts(pts):
        return [(x * scale, y * scale) for x, y in pts]

    # --- LAYER 1: TOPOLOGICAL DOTS (Underlay) ---
    if not hide_dots:
        for dp in debug_points:
            gx, gz = dp['pt']
            px, py = lib.world_to_pixel(gx, gz, target_size)
            sx, sy = px * scale, py * scale
            
            col = C_DANG if dp['status'] == 'dangling' else C_OK
            
            r = 6 
            draw.ellipse((sx-r, sy-r, sx+r, sy+r), fill=col)

    # --- LAYER 2: OCEAN SEED POINTS (BLUE) ---
    if seed_points:
        for sp in seed_points:
            lat, lon = sp['lat'], sp['lon']
            # We assume origin is provided or seeds already projected. 
            # In this context, we project on the fly for the debug map.
            # NOTE: Origin must be handled by the caller or passed in.
            # For simplicity, we assume seeds are already pixel-coords or the caller projects.
            # To stay consistent with render_debug_overlay, we'll draw them if px/py provided.
            if 'px' in sp and 'py' in sp:
                sx, sy = sp['px'] * scale, sp['py'] * scale
                r = 15 # Larger for visibility
                draw.ellipse((sx-r, sy-r, sx+r, sy+r), fill=C_SEED, outline=(255,255,255), width=2)

    # --- LAYER 3: OSM LINES ---
    for pts in original_lines:
        if len(pts) > 1:
            draw.line(scale_pts(pts), fill=C_OSM, width=2)
            
    # --- LAYER 4: CLOSURE LINES (Magenta) ---
    for pts in closures:
        if len(pts) > 1:
            draw.line(scale_pts(pts), fill=C_CLOSE, width=4)

    # --- LAYER 5: LABELS (Smart Placement) ---
    if not hide_dots:
        occupied_rects = []
        def intersects(r1, r2):
            return not (r1[2] < r2[0] or r1[0] > r2[2] or r1[3] < r2[1] or r1[1] > r2[3])

        for dp in debug_points:
            if dp['status'] != 'dangling' and not show_all_labels: 
                continue
            
            gx, gz = dp['pt']
            px, py = lib.world_to_pixel(gx, gz, target_size)
            sx, sy = px * scale, py * scale
            
            label = dp['id']
            if font:
                left, top, right, bottom = font.getbbox(label)
                w, h = right - left, bottom - top
            else:
                w, h = len(label) * 15, 30

            tx, ty = sx + 12, sy - 12
            for _ in range(5):
                rect = (tx, ty, tx + w, ty + h)
                collision = any(intersects(rect, existing) for existing in occupied_rects)
                if collision: ty += h + 2
                else: break
            
            occupied_rects.append((tx, ty, tx + w, ty + h))
            if font: draw.text((tx, ty), label, fill=(0,0,0), font=font)
            else: draw.text((tx, ty), label, fill=(0,0,0))
            
    img.save(output_path)
    return output_path

def composite_monolith(manifest, mask, layers, height_path, target_size):
    """
    Assembles the final image using the painter's algorithm.
    """
    master = Image.new('RGB', (target_size, target_size), COLOR_PAPER_TAN)
    draw = ImageDraw.Draw(master)
    
    if mask:
        water_layer = Image.new('RGB', (target_size, target_size), COLOR_WATER_BLUE)
        master = Image.composite(water_layer, master, mask)
        
    for pts in layers['water_inland']:
        if len(pts) > 2: draw.polygon(pts, fill=COLOR_WATER_BLUE)
        
    for pts in layers['coastline']:
        draw.line(pts, fill=COLOR_WATER_BLUE, width=3)
        
    for pts in layers['forest']:
        if len(pts) > 2: draw.polygon(pts, fill=COLOR_TACTICAL_GREEN)
        
    for pts in layers['roads']:
        draw.line(pts, fill=COLOR_ROAD_GREY, width=2)
        
    hs = generate_hillshade(height_path, target_size)
    if hs:
        hs_rgb = hs.convert('RGB')
        master = ImageChops.multiply(master, hs_rgb)
        
    out_path = os.path.join(manifest['base_path'], "monolith_raw.png")
    master.save(out_path)
    return out_path