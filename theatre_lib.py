"""
@file scripts/theatre_lib.py
@stamp 2025-12-25T21:30:00Z
@architectural-role Core Utility & Network Layer
@description Centralized library for spatial projections, logging, and robust network operations.
             Implements caching and retries to ensure pipeline resilience.
             STRICTLY ALIGNED WITH SPEC A11 (COORDINATE STANDARDS).
@core-principles
1. RESILIENCE: Automatic exponential backoff for all HTTP requests.
2. SINGLE TRUTH: One function (`get_latlon_bbox`) defines the theatre boundaries.
3. A11 COMPLIANCE: Z-Positive is South. Top-Left Image Origin.
"""

import os
import json
import math
import hashlib
import time
import logging
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# --- LOGGING SETUP ---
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

# --- CACHE CONFIG ---
CACHE_DIR = os.path.join(os.getcwd(), ".cache")
os.makedirs(CACHE_DIR, exist_ok=True)

# --- NETWORK CONFIG ---
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.nchc.org.tw/api/interpreter"
]

def get_session():
    """
    Returns a requests Session with retry logic configured.
    Retries on 500, 502, 503, 504 status codes.
    """
    session = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["HEAD", "GET", "POST"]
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session

def _get_cache_path(key):
    """Generates a file path for a cache key."""
    hashed = hashlib.md5(key.encode('utf-8')).hexdigest()
    return os.path.join(CACHE_DIR, hashed + ".json")

def load_manifest(theatre_id):
    """Resolves the Primary Source of Truth for a specific theatre."""
    base_path = os.path.join("public", "assets", "theatres", theatre_id)
    manifest_path = os.path.join(base_path, "manifest.json")
    
    if not os.path.exists(manifest_path):
        logger.error(f"Manifest missing at {manifest_path}")
        raise FileNotFoundError(f"Manifest missing at {manifest_path}")

    with open(manifest_path, 'r') as f:
        manifest = json.load(f)

    lat = manifest['origin']['lat']
    lon = manifest['origin']['lon']
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise ValueError(f"Invalid Lat/Lon in manifest: {lat}, {lon}")

    manifest['projection']['cosLat'] = math.cos(math.radians(lat))
    manifest['base_path'] = base_path
    
    return manifest

def latlon_to_mercator(lat, lon):
    mx = lon * ORIGIN_SHIFT / 180.0
    my = math.log(math.tan((90 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
    my = my * ORIGIN_SHIFT / 180.0
    return mx, my

def get_mercator_bbox(lat, lon, size_m=THEATRE_SIZE_M):
    """Returns (min_mx, min_my, max_mx, max_my) for USGS queries."""
    mx, my = latlon_to_mercator(lat, lon)
    cos_lat = math.cos(math.radians(lat))
    half_mercator = (size_m / 2.0) / cos_lat
    return (mx - half_mercator, my - half_mercator, mx + half_mercator, my + half_mercator)

def get_latlon_bbox(lat, lon, size_m=THEATRE_SIZE_M):
    """
    Returns (south, west, north, east) for OSM queries.
    Centralizes the 'Degrees per Meter' logic to prevent misalignment.
    """
    half = size_m / 2.0
    # 1 deg lat ~= 111.32 km
    deg_h = half / 111320.0
    
    cos_lat = math.cos(math.radians(lat))
    if abs(cos_lat) < 0.0001: cos_lat = 0.0001
        
    deg_w = deg_h / cos_lat
    
    return (lat - deg_h, lon - deg_w, lat + deg_h, lon + deg_w)

# --- A11 COORDINATE IMPLEMENTATION ---

def project_to_game(lat, lon, origin_mx, origin_my, cos_lat):
    """
    Transforms Geographic (Lat/Lon) to Game Space (X, Z).
    A11 Spec: Z is South Positive.
    """
    mx, my = latlon_to_mercator(lat, lon)
    
    # X = East (Positive)
    game_x = (mx - origin_mx) * cos_lat
    
    # Z = South (Positive). Mercator Y is North (Positive).
    # Therefore Z = -Y
    game_z = -(my - origin_my) * cos_lat
    
    return [round(game_x, 1), round(game_z, 1)]

def world_to_pixel(game_x, game_z, image_size, theatre_size=THEATRE_SIZE_M):
    """
    Transforms Game Coordinates (X, Z) to Texture UV/Pixel coordinates.
    A11 Spec: Top-Left Origin.
    """
    half = theatre_size / 2.0
    
    # U = (x + half) / size
    u = (game_x + half) / theatre_size
    
    # V = (z + half) / size
    # Z is South (+). V is Down (+). Aligned.
    v = (game_z + half) / theatre_size
    
    px = int(max(0, min(1, u)) * (image_size - 1))
    py = int(max(0, min(1, v)) * (image_size - 1))
    
    return (px, py)

# --- NETWORK UTILITIES ---

def query_overpass(query_str, timeout=180, use_cache=True):
    """Executes an Overpass API query with caching and mirror failover."""
    if use_cache:
        cache_path = _get_cache_path(query_str)
        if os.path.exists(cache_path):
            logger.info("   📦 Using Cached OSM Data")
            with open(cache_path, 'r') as f:
                return json.load(f)

    session = get_session()
    
    for idx, url in enumerate(OVERPASS_URLS):
        try:
            logger.info(f"   ► Attempting OSM mirror {idx + 1}: {url}")
            r = session.post(url, data=query_str, timeout=timeout)
            r.raise_for_status()
            
            if 'application/json' not in r.headers.get('Content-Type', ''):
                raise ValueError("Mirror returned non-JSON response.")
            
            data = r.json()
            
            if use_cache:
                with open(cache_path, 'w') as f:
                    json.dump(data, f)
            
            return data

        except Exception as e:
            logger.warning(f"   ⚠ Mirror {idx + 1} failed: {e}")
            if idx < len(OVERPASS_URLS) - 1:
                time.sleep(2)
            else:
                logger.critical("❌ FATAL: All OSM mirrors exhausted.")
                raise ConnectionError("Could not reach any functional OSM Overpass mirrors.")

def fetch_image(url, params, timeout=45, use_cache=True):
    """Robust image fetcher for USGS/ArcGIS servers."""
    from PIL import Image
    from io import BytesIO

    cache_key = f"{url}_{json.dumps(params, sort_keys=True)}"
    cache_path = _get_cache_path(cache_key) + ".bin"

    if use_cache and os.path.exists(cache_path):
        try:
            return Image.open(cache_path)
        except Exception:
            os.remove(cache_path)

    session = get_session()
    
    try:
        r = session.get(url, params=params, stream=True, timeout=timeout)
        r.raise_for_status()
        
        image_data = r.content
        
        if use_cache:
            with open(cache_path, 'wb') as f:
                f.write(image_data)
        
        return Image.open(BytesIO(image_data))
        
    except Exception as e:
        logger.error(f"      ❌ API Error: {e}")
        return None