"""
@file scripts/theatre_lib.py
@stamp 2026-01-23T092800+08:00
@architectural-role Core Domain Library
@description The Mathematical "Iron Core" of the pipeline.
             Responsible for Coordinate Systems (A11), Grid Definitions, Manifest Parsing,
             and centralized Logging configuration.
             Strictly separated from Network/IO concerns.
@core-principles
  1. SINGLE TRUTH: Defines Theatre Boundaries and the Z16 Grid Layout (84x84).
  2. A11 COMPLIANCE: Z-Positive is South. Top-Left Image Origin.
  3. PURE LOGIC: Contains no network or side-effect heavy code (except logging init).
@api-declaration
  - load_manifest(theatre_id) -> dict
  - latlon_to_mercator(lat, lon) -> tuple
  - project_to_game(lat, lon, origin_lat, origin_lon) -> tuple
  - unpack_global_pos(packed_x, packed_z) -> tuple
  - get_mercator_bbox(lat, lon, size_m) -> tuple
  - get_latlon_bbox(lat, lon, size_m) -> tuple
  - world_to_pixel(gx, gz, size, theatre_size) -> tuple
  - get_z16_tile_bounds(tx, ty) -> tuple
@contract
  assertions:
    purity: pure (math), stateful (logging/fs read)
    state_ownership: [logging_config]
    external_io: [file_read, stdout]
"""

import os
import json
import math
import logging

# --- LOGGING SETUP ---
# Centralized configuration ensures consistent format across all pipeline scripts
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("pipeline.log", mode='a')
    ]
)
logger = logging.getLogger("GridSalvo")

# --- PHYSICAL CONSTANTS ---
EARTH_RADIUS = 6378137.0
ORIGIN_SHIFT = 2.0 * math.pi * EARTH_RADIUS / 2.0
THEATRE_SIZE_M = 100000.0  

# --- GRID CONSTANTS (A10 Spec) ---
# The 100km theatre is divided into an 84x84 grid of "Z16 Containers".
# Each tile is approx 1190.47m wide.
Z16_GRID_DIVISIONS = 84
Z16_TILE_SIZE_M = THEATRE_SIZE_M / Z16_GRID_DIVISIONS

def load_manifest(theatre_id):
    """Resolves and validates the Primary Source of Truth for a specific theatre."""
    base_path = os.path.join("public", "assets", "theatres", theatre_id)
    manifest_path = os.path.join(base_path, "manifest.json")
    
    if not os.path.exists(manifest_path):
        logger.error(f"Manifest missing at {manifest_path}")
        raise FileNotFoundError(f"Manifest missing at {manifest_path}")

    with open(manifest_path, 'r') as f:
        manifest = json.load(f)

    # Validate Origin
    lat = manifest['origin']['lat']
    lon = manifest['origin']['lon']
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise ValueError(f"Invalid Lat/Lon in manifest: {lat}, {lon}")

    # Inject runtime-calculated projection constants
    manifest['projection']['cosLat'] = math.cos(math.radians(lat))
    manifest['base_path'] = base_path
    
    return manifest

# --- A11 COORDINATE MATH ---

def latlon_to_mercator(lat, lon):
    """
    Converts WGS84 Lat/Lon to Web Mercator (EPSG:3857) Meters.
    """
    mx = lon * ORIGIN_SHIFT / 180.0
    # Avoid singularity at poles
    lat = max(min(lat, 85.05112878), -85.05112878)
    my = math.log(math.tan((90 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
    my = my * ORIGIN_SHIFT / 180.0
    return mx, my

def project_to_game(target_lat, target_lon, origin_lat, origin_lon):
    """
    Transforms Geographic (Lat/Lon) to Game Space (X, Z).
    A11 Spec: 
      - Origin is (0,0,0)
      - X is East (Positive)
      - Z is South (Positive) (Inverted Mercator Y)
      - Scale Factor = cos(origin_lat)
    """
    # 1. Convert both to Mercator
    target_mx, target_my = latlon_to_mercator(target_lat, target_lon)
    origin_mx, origin_my = latlon_to_mercator(origin_lat, origin_lon)
    
    # 2. Calculate Scale Factor
    cos_lat = math.cos(math.radians(origin_lat))
    
    # 3. Apply Transform
    # X = East (Positive)
    game_x = (target_mx - origin_mx) * cos_lat
    
    # Z = South (Positive). Mercator Y is North (Positive).
    # Therefore Z = -(Delta Y)
    game_z = -(target_my - origin_my) * cos_lat
    
    return game_x, game_z

def unpack_global_pos(packed_x, packed_z):
    """
    Converts Int32 Centimeters (Storage) to Float32 Meters (Runtime).
    A11.5 Spec: Storage is cm.
    """
    return float(packed_x) / 100.0, float(packed_z) / 100.0

def get_mercator_bbox(lat, lon, size_m=THEATRE_SIZE_M):
    """Returns (min_mx, min_my, max_mx, max_my) for USGS queries."""
    mx, my = latlon_to_mercator(lat, lon)
    cos_lat = math.cos(math.radians(lat))
    # Correct scale factor application: Mercator units are larger away from equator
    half_mercator = (size_m / 2.0) / cos_lat
    return (mx - half_mercator, my - half_mercator, mx + half_mercator, my + half_mercator)

def get_latlon_bbox(lat, lon, size_m=THEATRE_SIZE_M):
    """
    Returns (south, west, north, east) for OSM queries.
    Centralizes the 'Degrees per Meter' logic to prevent misalignment.
    """
    half = size_m / 2.0
    # 1 deg lat ~= 111.32 km (Constant)
    deg_h = half / 111320.0
    
    # 1 deg lon changes with latitude
    cos_lat = math.cos(math.radians(lat))
    if abs(cos_lat) < 0.0001: cos_lat = 0.0001
        
    deg_w = deg_h / cos_lat
    
    return (lat - deg_h, lon - deg_w, lat + deg_h, lon + deg_w)

def world_to_pixel(game_x, game_z, image_size, theatre_size=THEATRE_SIZE_M):
    """
    Transforms Game Coordinates (X, Z) to Texture UV/Pixel coordinates.
    A11 Spec: Top-Left Origin.
    Clamping removed to allow overshooting vectors to run off the map for mask sealing.
    """
    half = theatre_size / 2.0
    
    # U = (x + half) / size
    u = (game_x + half) / theatre_size
    
    # V = (z + half) / size
    # Z is South (+). Image Y is Down (+). 
    # Since Z increases South (Down), V increases with Z.
    v = (game_z + half) / theatre_size
    
    # Calculate pixel indices without clamping. 
    # PIL ImageDraw handles out-of-bounds line endpoints correctly.
    px = int(u * (image_size - 1))
    py = int(v * (image_size - 1))
    
    return (px, py)

def get_z16_tile_bounds(tx, ty):
    """
    Calculates Game Space bounds for a Z16 grid tile.
    Origin (0,0) is Center. X+ East, Z+ South.
    Grid (0,0) is Top-Left (North-West) of the theatre.
    
    Args:
        tx (int): Column index (0 to 83)
        ty (int): Row index (0 to 83)
        
    Returns:
        tuple: (min_x, min_z, max_x, max_z)
    """
    half = THEATRE_SIZE_M / 2.0
    
    # Left edge of column tx
    min_x = -half + (tx * Z16_TILE_SIZE_M)
    max_x = min_x + Z16_TILE_SIZE_M
    
    # Top edge of row ty (Game Z is negative North)
    # Grid 0 is North-most (Min Z)
    min_z = -half + (ty * Z16_TILE_SIZE_M)
    max_z = min_z + Z16_TILE_SIZE_M
    
    return (min_x, min_z, max_x, max_z)