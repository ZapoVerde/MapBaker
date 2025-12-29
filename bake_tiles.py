from dotenv import load_dotenv
load_dotenv() 

"""
@file scripts/bake_tiles.py
@stamp 2025-12-22T06:10:00Z
@architectural-role Build Tool
@description High-performance parallel tile compositor. Implements a "Double Pipeline" architecture.
@updates
  - added smart-sync logic: only deletes local files if --force is used.
  - prioritized local file existence checks before baking.
@contract
  assertions:
    purity: stateful
    state_ownership: [process_pool, thread_pool, file_system]
    external_io: [file_read, file_write, https_put]
"""

import os
import sys
import json
import math
import argparse
import time
import multiprocessing
import subprocess 
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
import numpy as np
from PIL import Image, ImageDraw, ImageChops
from datetime import datetime, timezone, timedelta

import theatre_lib as lib
import config
import uploader

# --- CONSTANTS ---
TILE_SIZE = config.TILE_SIZE
MONOLITH_SIZE = config.VISUAL_TEXTURE_SIZE
PHYSICS_SIZE = config.TEXTURE_SIZE

# Tuning
_cpu_count = multiprocessing.cpu_count() # Rename 'count' to '_cpu_count'
if _cpu_count <= 2:
    BAKE_WORKERS = _cpu_count
else:
    BAKE_WORKERS = min(4, _cpu_count - 1)
UPLOAD_THREADS = 20

# Palette
PALETTE = {
    'WATER': (147, 197, 253),
    'FOREST': (167, 190, 154),
    'FIELD': (245, 245, 220),
    'URBAN': (209, 213, 219),
}

# Hillshading
AZIMUTH = 315.0
ALTITUDE = 45.0
Z_EXAGGERATION = 2.8

# --- GLOBAL WORKER STATE ---
_worker_shade_engine = None
_worker_land_engine = None

# --- GEOMETRY HELPERS ---

def latlon_to_tile(lat, lon, zoom):
    mx, my = lib.latlon_to_mercator(lat, lon)
    res = (2.0 * math.pi * lib.EARTH_RADIUS) / (256.0 * (2**zoom))
    px = (mx + lib.ORIGIN_SHIFT) / res
    py = (lib.ORIGIN_SHIFT - my) / res
    return int(px / 256), int(py / 256)

def tile_bounds_meters(tx, ty, zoom):
    res = (2.0 * math.pi * lib.EARTH_RADIUS) / (256.0 * (2**zoom))
    min_x = (tx * 256 * res) - lib.ORIGIN_SHIFT
    max_y = lib.ORIGIN_SHIFT - (ty * 256 * res)
    max_x = min_x + (256 * res)
    min_y = max_y - (256 * res)
    return min_x, min_y, max_x, max_y

# --- ENGINE CLASSES ---

class HillshadeEngine:
    def __init__(self, heightmap_path, max_altitude):
        self.img = Image.open(heightmap_path)
        if self.img.mode != 'I;16':
            self.img = self.img.convert('I;16')
        self.width, self.height = self.img.size
        
        self.raw_dem = np.array(self.img).astype(float) / 65535.0
        
        dem = self.raw_dem * max_altitude * Z_EXAGGERATION
        meters_per_px = lib.THEATRE_SIZE_M / self.width
        grad_y, grad_x = np.gradient(dem, meters_per_px, meters_per_px)
        slope = np.pi/2.0 - np.arctan(np.sqrt(grad_x**2 + grad_y**2))
        aspect = np.arctan2(-grad_y, grad_x)
        az_rad = math.radians(AZIMUTH)
        alt_rad = math.radians(ALTITUDE)
        
        shaded = np.sin(alt_rad) * np.sin(slope) + np.cos(alt_rad) * np.cos(slope) * np.cos(az_rad - aspect)
        shaded = 0.45 + (shaded + 1.0) / 2.0 * 0.55
        
        self.relief_buffer = Image.fromarray((shaded * 255).astype(np.uint8))

    def export_binary_heightmap(self, output_path, target_size):
        resized_img = self.img.resize((target_size, target_size), Image.Resampling.BILINEAR)
        arr = np.array(resized_img).astype(np.uint16)
        with open(output_path, 'wb') as f:
            f.write(arr.tobytes())

    def get_relief_crop(self, game_bounds, size):
        return self._crop_image(self.relief_buffer, game_bounds, size, Image.Resampling.BILINEAR)

    def _crop_image(self, img_source, game_bounds, size, method):
        half = lib.THEATRE_SIZE_M / 2.0
        l = ((game_bounds[0] + half) / lib.THEATRE_SIZE_M) * self.width
        r = ((game_bounds[2] + half) / lib.THEATRE_SIZE_M) * self.width
        t = (1.0 - (game_bounds[3] + half) / lib.THEATRE_SIZE_M) * self.height
        b = (1.0 - (game_bounds[1] + half) / lib.THEATRE_SIZE_M) * self.height
        return img_source.crop((l, t, r, b)).resize((size, size), method)

class LandclassEngine:
    def __init__(self, landclass_path, vectors_path, override_path, shade_engine):
        with open(landclass_path, 'r') as f:
            self.raw_land = json.load(f)
        with open(vectors_path, 'r') as f:
            self.raw_vectors = json.load(f)
        
        self.layers = {}
        for key, polygons in self.raw_land.items():
            bucket = []
            for p in polygons:
                if not p or len(p) < 3: continue
                xs, ys = [pt[0] for pt in p], [pt[1] for pt in p]
                bucket.append({ 'pts': p, 'aabb': (min(xs), min(ys), max(xs), max(ys)) })
            self.layers[key] = bucket

        self.roads = {}
        for key in config.ROAD_STYLES.keys():
            self.roads[key] = []
            lines = self.raw_vectors.get(key, [])
            for line in lines:
                if len(line) < 2: continue
                xs = [pt[0] for pt in line]
                ys = [pt[1] for pt in line]
                self.roads[key].append({ 'pts': line, 'aabb': (min(xs), min(ys), max(xs), max(ys)) })

        if os.path.exists(override_path):
            ovr = Image.open(override_path).convert('L').resize((MONOLITH_SIZE, MONOLITH_SIZE))
            self.ocean_mask = ovr.point(lambda p: 255 - p)
        else:
            self.ocean_mask = self._generate_hybrid_mask(shade_engine)

    def _generate_hybrid_mask(self, shade_engine):
        mask = Image.new('L', (MONOLITH_SIZE, MONOLITH_SIZE), 0)
        draw = ImageDraw.Draw(mask)
        coastlines = self.raw_vectors.get('coastline', [])
        half = lib.THEATRE_SIZE_M / 2.0
        scale = MONOLITH_SIZE / lib.THEATRE_SIZE_M
        
        for line in coastlines:
            if len(line) < 2: continue
            screen_pts = []
            for pt in line:
                sx = (pt[0] + half) * scale
                sy = (1.0 - (pt[1] + half) / lib.THEATRE_SIZE_M) * MONOLITH_SIZE 
                screen_pts.append((sx, sy))
            draw.line(screen_pts, fill=255, width=2)

        dem_preview = np.array(Image.fromarray(shade_engine.raw_dem).resize((MONOLITH_SIZE, MONOLITH_SIZE), Image.Resampling.NEAREST))
        seeds = []
        rows, cols = dem_preview.shape
        
        def check_seed(r, c):
            if dem_preview[r, c] <= 0.0001 and mask.getpixel((c, r)) == 0:
                seeds.append((c, r))
                
        for c in range(0, cols, 8): check_seed(0, c); check_seed(rows-1, c)
        for r in range(0, rows, 8): check_seed(r, 0); check_seed(r, cols-1)
            
        if seeds:
            for seed in seeds:
                if mask.getpixel(seed) == 0:
                    ImageDraw.floodfill(mask, seed, 255)
        return mask

    def get_water_mask(self, size, game_bounds):
        half = lib.THEATRE_SIZE_M / 2.0
        l = ((game_bounds[0] + half) / lib.THEATRE_SIZE_M) * MONOLITH_SIZE
        r = ((game_bounds[2] + half) / lib.THEATRE_SIZE_M) * MONOLITH_SIZE
        t = (1.0 - (game_bounds[3] + half) / lib.THEATRE_SIZE_M) * MONOLITH_SIZE
        b = (1.0 - (game_bounds[1] + half) / lib.THEATRE_SIZE_M) * MONOLITH_SIZE
        return self.ocean_mask.crop((l, t, r, b)).resize((size, size), Image.Resampling.NEAREST)

    def paint_tile(self, size, game_bounds):
        img = Image.new('RGB', (size, size), PALETTE['FIELD'])
        draw = ImageDraw.Draw(img)
        
        min_gx, min_gy, max_gx, max_gy = game_bounds
        w_m, h_m = max_gx - min_gx, max_gy - min_gy
        pixels_per_meter = size / (max_gx - min_gx)
        
        def to_screen(pts):
            return [((pt[0] - min_gx) / w_m * size, (max_gy - pt[1]) / h_m * size) for pt in pts]

        def draw_poly_layer(data, color):
            if not data: return
            for feat in data:
                fmin_x, fmin_y, fmax_x, fmax_y = feat['aabb']
                if fmin_x > max_gx or fmax_x < min_gx or fmin_y > max_gy or fmax_y < min_gy: continue
                draw.polygon(to_screen(feat['pts']), fill=color)

        draw_poly_layer(self.layers.get('fields', []), PALETTE['FIELD'])
        draw_poly_layer(self.layers.get('forest', []), PALETTE['FOREST'])
        draw_poly_layer(self.layers.get('urban', []), PALETTE['URBAN'])
        draw_poly_layer(self.layers.get('water', []), PALETTE['WATER'])

        layer_order = ['tracks', 'residential', 'secondaries', 'primaries', 'motorways']
        
        for r_type in layer_order:
            if r_type not in config.ROAD_STYLES: continue
            style = config.ROAD_STYLES[r_type]
            width_px = max(1, int(style['w'] * pixels_per_meter * 1.4))
            for road in self.roads.get(r_type, []):
                fmin_x, fmin_y, fmax_x, fmax_y = road['aabb']
                if fmin_x > max_gx or fmax_x < min_gx or fmin_y > max_gy or fmax_y < min_gy: continue
                draw.line(to_screen(road['pts']), fill=style['case'], width=width_px, joint='curve')

        for r_type in layer_order:
            if r_type not in config.ROAD_STYLES: continue
            style = config.ROAD_STYLES[r_type]
            width_px = max(1, int(style['w'] * pixels_per_meter))
            for road in self.roads.get(r_type, []):
                fmin_x, fmin_y, fmax_x, fmax_y = road['aabb']
                if fmin_x > max_gx or fmax_x < min_gx or fmin_y > max_gy or fmax_y < min_gy: continue
                if width_px < 1: continue
                draw.line(to_screen(road['pts']), fill=style['fill'], width=width_px, joint='curve')

        mask_crop = self.get_water_mask(size, game_bounds)
        mask_arr = np.array(mask_crop)
        img_arr = np.array(img)
        is_ocean = mask_arr > 128
        img_arr[is_ocean] = PALETTE['WATER']
        return Image.fromarray(img_arr, 'RGB')

# --- MULTIPROCESSING WORKERS ---

def init_worker(theatre_id, max_alt):
    global _worker_shade_engine, _worker_land_engine
    try:
        manifest = lib.load_manifest(theatre_id)
        base_dir = manifest['base_path']
        h_path = os.path.join(base_dir, "heightmap.png")
        l_path = os.path.join(base_dir, config.LANDCLASS_FILENAME)
        v_path = os.path.join(base_dir, config.VECTORS_FILENAME)
        o_path = os.path.join(base_dir, "ocean_override.png")
        _worker_shade_engine = HillshadeEngine(h_path, max_alt)
        _worker_land_engine = LandclassEngine(l_path, v_path, o_path, _worker_shade_engine)
    except Exception as e:
        print(f"Worker Init Failed: {e}")
        raise e

def bake_tile_task(bounds, vis_path):
    try:
        os.makedirs(os.path.dirname(vis_path), exist_ok=True)
        t_base = _worker_land_engine.paint_tile(TILE_SIZE, bounds)
        t_shade = _worker_shade_engine.get_relief_crop(bounds, TILE_SIZE).convert('RGB')
        t_water = _worker_land_engine.get_water_mask(TILE_SIZE, bounds)
        t_shade.paste((255, 255, 255), (0, 0), t_water)
        final_vis = ImageChops.multiply(t_base, t_shade)
        final_vis.save(vis_path)
        try:
            subprocess.run(['pngquant', '--force', '--ext', '.png', '--speed', '1', vis_path], 
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError: pass
        return vis_path
    except Exception as e:
        return f"Error: {e}"

# --- ORCHESTRATOR ---
def bake_theatre_parallel(theatre_id, max_zoom, force_rebake, upload, keep_local, check_cloud=False):
    """
    Orchestrates the parallel generation and synchronization of theatre assets.
    
    Logic Flow:
    1.  Initialize foundation assets (Monoliths).
    2.  If (upload + check_cloud), fetch existing R2 inventory to skip redundant work.
    3.  Iterate through all tiles:
        - If FORCE: Bake & Upload.
        - If CHECK_CLOUD: Bake & Upload only if missing from R2.
        - If STANDARD: Bake & Upload only if missing locally.
    4.  Stream uploads in background threads.
    5.  Cleanup local files ONLY if force=True (Streaming Mode).
    """
    try: manifest = lib.load_manifest(theatre_id)
    except FileNotFoundError as e: print(f"❌ FATAL: {e}"); return
        
    max_alt = manifest['projection']['maxAltitude']
    cos_lat = manifest['projection']['cosLat']
    base_dir = manifest['base_path']
    s3 = uploader.get_client() if upload else None
    
    # --- 0. CONFIGURATION & SAFETY ---
    # We only allow auto-deletion of tiles (Streaming Mode) if the user explicitly 
    # forced a rebuild. Otherwise, we assume 'Safe Mode' and keep files.
    allow_cleanup = force_rebake and not keep_local
    

    print(f"\n⚙️  Sync Config: Force={force_rebake}, Upload={upload}, CheckCloud={check_cloud}")
    print(f"   🛡️  Cleanup Policy: {'STREAMING (Delete after upload)' if allow_cleanup else 'SAFE (Keep local files)'}")    
    print(f"   💻 Hardware: Detected {_cpu_count} CPU Cores. Spawning {BAKE_WORKERS} Bake Workers.")

    # --- 1. FOUNDATION (SEQUENTIAL) ---
    print(f"\n🏗️  Step 1: Synchronizing Foundation Assets...")
    h_path = os.path.join(base_dir, "heightmap.png")
    l_path = os.path.join(base_dir, config.LANDCLASS_FILENAME)
    v_path = os.path.join(base_dir, config.VECTORS_FILENAME)
    o_path = os.path.join(base_dir, "ocean_override.png")
    
    shade_engine = HillshadeEngine(h_path, max_alt)
    land_engine = LandclassEngine(l_path, v_path, o_path, shade_engine)

    # 1.1 Binary Heightmap
    bin_path = os.path.join(base_dir, config.HEIGHT_FILENAME)
    if force_rebake or not os.path.exists(bin_path):
        shade_engine.export_binary_heightmap(bin_path, PHYSICS_SIZE)
    if upload:
        uploader.upload_file_sync(s3, bin_path, f"{theatre_id}/{config.HEIGHT_FILENAME}", delete_after=False)

    # 1.2 Monolith
    topo_mono_path = os.path.join(base_dir, config.TOPO_FILENAME)
    if force_rebake or not os.path.exists(topo_mono_path):
        half_t = lib.THEATRE_SIZE_M / 2.0
        full_bounds = (-half_t, -half_t, half_t, half_t)
        base_monolith = land_engine.paint_tile(MONOLITH_SIZE, full_bounds)
        relief_monolith = shade_engine.get_relief_crop(full_bounds, MONOLITH_SIZE).convert('RGB')
        water_mask = land_engine.get_water_mask(MONOLITH_SIZE, full_bounds)
        relief_monolith.paste((255, 255, 255), (0, 0), water_mask)
        topo_mono = ImageChops.multiply(base_monolith, relief_monolith)
        topo_mono.save(topo_mono_path, quality=85)
    
    if upload:
        uploader.upload_file_sync(s3, topo_mono_path, f"{theatre_id}/{config.TOPO_FILENAME}", delete_after=False)

    # Cleanup large objects before forking
    del shade_engine, land_engine
    import gc; gc.collect()

    # --- 2. CLOUD INVENTORY CHECK (OPTIONAL) ---
    # Essential for CI/CD runners that start with an empty disk. 
    # Without this, they would rebuild everything every time.
    remote_inventory = set()
    if upload and check_cloud:
        remote_inventory = uploader.get_remote_manifest(s3, theatre_id)

    # --- 3. PARALLEL TILES ---
    print(f"\n🚀 Step 2: Parallel Tile Sync ({BAKE_WORKERS} Workers)...")
    topo_dir = os.path.join(base_dir, "tiles", "topo")
    lat, lon = manifest['origin']['lat'], manifest['origin']['lon']
    cx, cy = lib.latlon_to_mercator(lat, lon)
    target_zooms = [z for z in config.ZOOM_LEVELS if z <= max_zoom]
    
    up_executor = ThreadPoolExecutor(max_workers=UPLOAD_THREADS) if upload else None
    
    try:
        with ProcessPoolExecutor(max_workers=BAKE_WORKERS, initializer=init_worker, initargs=(theatre_id, max_alt)) as bake_pool:
            for z in target_zooms:
                print(f"\n--- Zoom Level {z} ---")
                uploader.reset_counter()
                
                # Calculate bounds
                deg_h = (lib.THEATRE_SIZE_M / 2.0) / 111320.0
                deg_w = deg_h / cos_lat
                n, s = lat + deg_h, lat - deg_h
                e, w = lon + deg_w, lon - deg_w
                tl_x, tl_y = latlon_to_tile(n, w, z)
                br_x, br_y = latlon_to_tile(s, e, z)
                tl_x -= 1; tl_y -= 1; br_x += 1; br_y += 1
                
                futures = {}
                stats = {'baked': 0, 'uploaded': 0, 'skipped': 0}
                
                for x in range(tl_x, br_x + 1):
                    for y in range(tl_y, br_y + 1):
                        vis_path = os.path.join(topo_dir, str(z), str(x), f"{y}.png")
                        r2_key = f"{theatre_id}/tiles/topo/{z}/{x}/{y}.png"
                        
                        exists_locally = os.path.exists(vis_path)
                        exists_remote = r2_key in remote_inventory
                        
                        should_bake = False
                        
                        # DECISION MATRIX
                        if force_rebake:
                            should_bake = True
                        elif check_cloud:
                            # CI Mode: Bake only if missing from Cloud
                            should_bake = not exists_remote
                        else:
                            # Local Mode: Bake only if missing from Disk
                            should_bake = not exists_locally

                        if should_bake:
                            mm = tile_bounds_meters(x, y, z)
                            bounds = ((mm[0] - cx) * cos_lat, (mm[1] - cy) * cos_lat, (mm[2] - cx) * cos_lat, (mm[3] - cy) * cos_lat)
                            fut = bake_pool.submit(bake_tile_task, bounds, vis_path)
                            futures[fut] = (vis_path, r2_key)
                            stats['baked'] += 1
                        
                        elif upload and not exists_remote and exists_locally:
                            # Catch-up: Exists locally, but not on cloud. Upload it.
                            up_executor.submit(uploader.upload_task, s3, vis_path, r2_key, False) # Never delete existing local files in catch-up
                            stats['uploaded'] += 1
                        
                        else:
                            stats['skipped'] += 1
                
                # Process Results
                if stats['baked'] > 0:
                    print(f"   🔨 Baking {stats['baked']} tiles...")
                    completed = 0
                    level_start_time = time.time()
                    
                    # Define the UTC+8 Timezone
                    tz_perth = timezone(timedelta(hours=8))

                    for fut in as_completed(futures):
                        result = fut.result()
                        vis_path, r2_key = futures[fut]
                        
                        if isinstance(result, str) and result.startswith("Error"): 
                            print(f"\n❌ Bake Error: {result}")
                        elif upload:
                            up_executor.submit(uploader.upload_task, s3, vis_path, r2_key, allow_cleanup)
                        
                        completed += 1
                        
                        if completed % 1000 == 0 or completed == stats['baked']:
                            # Generate Timestamp
                            ts = datetime.now(tz_perth).strftime('%H:%M:%S')
                            
                            elapsed = time.time() - level_start_time
                            speed = completed / elapsed if elapsed > 0 else 0
                            remaining = stats['baked'] - completed
                            eta_mins = (remaining / speed) / 60 if speed > 0 else 0
                            
                            # Log with Timestamp
                            print(f"[{ts}] 📈 Progress: {completed:6,}/{stats['baked']:6,} tiles "
                                  f"| Speed: {speed:4.1f} t/s "
                                  f"| ETA: {eta_mins:4.1f}m", flush=True)
                
                if stats['uploaded'] > 0:
                    print(f"   ☁️  Skipped {stats['uploaded']} existing tiles (Cloud Match).")
                
                if stats['skipped'] > 0 and not upload:
                    print(f"   ⏩ Skipped {stats['skipped']} tiles (Local Match).")

                if stats['uploaded'] > 0:
                    print(f"   ☁️  Uploading {stats['uploaded']} existing local tiles...")
                
                if stats['skipped'] > 0 and not upload:
                    print(f"   ⏩ Skipped {stats['skipped']} tiles (Up to date)")

    finally:
        if upload:
            print("\n⏳ Finishing background uploads...")
            up_executor.shutdown(wait=True)

    print(f"\n✨ COMPLETE: Theatre '{theatre_id}' synchronized.")

if __name__ == "__main__":
    # 1. Initialize the parser FIRST
    parser = argparse.ArgumentParser(description="Parallel Tile Baker")
    
    # 2. Then add all the arguments
    parser.add_argument("theatre_id", type=str)
    parser.add_argument("--max-zoom", type=int, default=17)
    parser.add_argument("--force", action="store_true", help="Force re-bake and allow deletion")
    parser.add_argument("--upload", action="store_true", help="Upload assets to R2")
    parser.add_argument("--keep-local", action="store_true", help="Prevent deletion of local tile files")
    parser.add_argument("--check-cloud", action="store_true", help="Check R2 inventory (CI/CD)")
    
    # 3. Parse arguments
    args = parser.parse_args()
    
    # 4. Run the function
    multiprocessing.freeze_support()
    bake_theatre_parallel(args.theatre_id, args.max_zoom, args.force, args.upload, args.keep_local, args.check_cloud)