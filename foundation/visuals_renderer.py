"""
@file scripts/foundation/visuals_renderer.py
@stamp 2026-01-23T12:50:00+08:00
@architectural-role Business Logic (Rendering)
@description The Painter. Handles PIL/Pillow operations for generating the visual monolith.
             Updated to prevent open water segments (e.g. fragmented riverbanks) from being 
             incorrectly rendered as closed polygons.
@core-principles
  1. GEOMETRIC FIDELITY: Only fills polygons that are explicitly closed loops.
  2. CONTEXTUAL DEBUGGING: Supports background masks in debug views.
  3. COMPOSITE INTEGRITY: Orchestrates layers to ensure water is correctly masked by land.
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
C_OSM = (0, 0, 0)         # Standard black for coastline guide
C_RIVER_VEC = (50, 50, 200) # Deep blue for river guide
C_CLOSE = (255, 0, 255)   # Magenta for manual closures/bridges
C_DANG = (255, 0, 0)      # Red for dangling endpoints
C_OK = (0, 200, 0)        # Green for closed/accounted-for endpoints
C_SEED = (0, 0, 255)      # Bright blue for ocean seeds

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
    """
    Saves a High-Res (8K) debug image for topology verification.
    If a mask is provided, the background is initialized with the Ocean/Land color scheme.
    Markers and labels are layered beneath vector lines for clarity.
    """
    debug_size = 8192
    scale = debug_size / target_size
    
    # 1. Base Layer (Tan Paper)
    img = Image.new('RGB', (debug_size, debug_size), COLOR_PAPER_TAN)
    
    # 2. Composite Ocean Mask (if provided)
    if mask:
        # Scale mask up to debug resolution
        scaled_mask = mask.resize((debug_size, debug_size), resample=Image.NEAREST)
        water_fill = Image.new('RGB', (debug_size, debug_size), COLOR_WATER_BLUE)
        # Composite places water_fill where mask is 1 (white), keeps img where 0
        img = Image.composite(water_fill, img, scaled_mask)
    
    draw = ImageDraw.Draw(img)
    
    # Font Logic
    font = None
    font_size = 36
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

    # Layer 1: Endpoint Dots (Beneath lines)
    if not hide_dots:
        for dp in debug_points:
            gx, gz = dp['pt']
            px, py = lib.world_to_pixel(gx, gz, target_size)
            sx, sy = px * scale, py * scale
            col = C_DANG if dp['status'] == 'dangling' else C_OK
            r = 8 
            draw.ellipse((sx-r, sy-r, sx+r, sy+r), fill=col, outline=(0,0,0), width=1)

    # Layer 2: Labels (Beneath lines, transparent background)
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
                w, h = len(label) * 18, 40

            tx, ty = sx + 15, sy - 15
            for _ in range(12):
                rect = (tx, ty, tx + w, ty + h)
                if any(intersects(rect, existing) for existing in occupied_rects):
                    ty += h + 4
                else:
                    break
            
            occupied_rects.append((tx, ty, tx + w, ty + h))
            
            if font: 
                draw.text((tx, ty), label, fill=(0,0,0), font=font)
            else: 
                draw.text((tx, ty), label, fill=(0,0,0))

    # Layer 3: Original Vectors (On top)
    for pts in original_lines:
        if len(pts) > 1: 
            draw.line(scale_pts(pts), fill=line_color, width=2)
            
    # Layer 4: Manual Closures / Bridges
    for pts in closures:
        if len(pts) > 1: 
            draw.line(scale_pts(pts), fill=C_CLOSE, width=5)

    # Layer 5: Priority Markers (Seed points)
    if seed_points:
        for sp in seed_points:
            if 'px' in sp and 'py' in sp:
                sx, sy = sp['px'] * scale, sp['py'] * scale
                r = 20 
                draw.ellipse((sx-r, sy-r, sx+r, sy+r), fill=C_SEED, outline=(255,255,255), width=3)
            
    img.save(output_path)
    return img

def composite_monolith(manifest, mask, layers, height_path, target_size):
    """
    Assembles the final image using the painter's algorithm.
    Order: Land -> Forests -> Hillshade -> Ocean Mask -> Inland Water -> Waterways -> Roads.
    """
    master = Image.new('RGB', (target_size, target_size), COLOR_PAPER_TAN)
    draw = ImageDraw.Draw(master)
    
    # 1. Forests / Vegetation
    for pts in layers['forest']:
        if len(pts) > 2: 
            draw.polygon(pts, fill=COLOR_TACTICAL_GREEN)

    # 2. Hillshading
    hs = generate_hillshade(height_path, target_size)
    if hs:
        hs_rgb = hs.convert('RGB')
        master = ImageChops.multiply(master, hs_rgb)

    # 3. Ocean Composite (Masked)
    if mask:
        water_layer = Image.new('RGB', (target_size, target_size), COLOR_WATER_BLUE)
        master = Image.composite(water_layer, master, mask)
        
    draw = ImageDraw.Draw(master)

    # 4. Inland Water (Polygons / Lakes)
    # Check for closure to prevent open riverbanks from artifacting as polygons
    if 'water_inland' in layers:
        for pts in layers['water_inland']:
            if len(pts) > 2:
                if pts[0] == pts[-1]:
                    # Closed loop: Safe to fill
                    draw.polygon(pts, fill=COLOR_WATER_BLUE)
                else:
                    # Open segment: Draw as line (bank)
                    draw.line(pts, fill=COLOR_WATER_BLUE, width=2)

    # 5. Waterways (Granular Hierarchy)
    # Rivers (Bold)
    if 'rivers' in layers:
        for pts in layers['rivers']:
            if len(pts) > 1: 
                draw.line(pts, fill=COLOR_WATER_BLUE, width=4)
            
    # Canals
    if 'canals' in layers:
        for pts in layers['canals']:
            if len(pts) > 1: 
                draw.line(pts, fill=COLOR_WATER_BLUE, width=3)
            
    # Streams (Subtle)
    if 'streams' in layers:
        for pts in layers['streams']:
            if len(pts) > 1: 
                draw.line(pts, fill=COLOR_WATER_BLUE, width=1)

    # 6. Roads
    for pts in layers['roads']:
        draw.line(pts, fill=COLOR_ROAD_GREY, width=2)
        
    out_path = os.path.join(manifest['base_path'], "monolith_raw.png")
    master.save(out_path)
    return out_path