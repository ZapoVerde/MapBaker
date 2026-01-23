"""
@file scripts/network.py
@stamp 2026-01-23T12:50:00+08:00
@architectural-role Infrastructure Layer
@description Dedicated networking client for the pipeline.
             Handles HTTP sessions, Retries, Caching, and specific API interactions
             (Overpass, ArcGIS ImageServer, ArcGIS MapServer).
@core-principles
  1. RESILIENCE: Automatic exponential backoff for all HTTP requests via urllib3.
  2. CACHING: Local file-based caching to prevent IP bans and speed up re-runs.
  3. OBSERVABILITY: Logs all IO operations to the central logger.
@api-declaration
  - query_overpass(query_str, timeout, use_cache) -> dict
  - query_arcgis_vectors(service_url, layer_id, bbox, timeout, use_cache) -> dict
  - fetch_image(url, params, timeout, use_cache) -> PIL.Image
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem_cache]
    external_io: [https_apis, file_read, file_write]
"""

import os
import json
import hashlib
import time
import logging
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from io import BytesIO
from PIL import Image

# --- CONFIGURATION ---
CACHE_DIR = os.path.join(os.getcwd(), ".cache")
os.makedirs(CACHE_DIR, exist_ok=True)

# Overpass Mirrors (Geo-redundancy)
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.nchc.org.tw/api/interpreter"
]

# Shared Logger
logger = logging.getLogger("GridSalvo")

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
    """Generates a unique file path for a cache key based on MD5 hash."""
    hashed = hashlib.md5(key.encode('utf-8')).hexdigest()
    return os.path.join(CACHE_DIR, hashed + ".json")

def query_overpass(query_str, timeout=180, use_cache=True):
    """
    Executes an Overpass API query with caching and mirror failover.
    
    Args:
        query_str (str): The Overpass QL query string.
        timeout (int): Seconds before giving up on a request.
        use_cache (bool): If True, checks local disk before network.
        
    Returns:
        dict: The JSON response from OSM.
    """
    cache_path = None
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
            
            if use_cache and cache_path:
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

def query_arcgis_vectors(service_url, layer_id, bbox, timeout=60, use_cache=True):
    """
    Queries an ArcGIS MapServer Layer for GeoJSON features within a BBox.
    
    Args:
        service_url (str): Base URL of the MapServer.
        layer_id (int): ID of the layer to query.
        bbox (tuple): (min_x, min_y, max_x, max_y) in the service's projection (usually 3857).
        timeout (int): Request timeout.
        use_cache (bool): Enable file caching.
        
    Returns:
        dict: GeoJSON FeatureCollection.
    """
    # Construct endpoint
    endpoint = f"{service_url}/{layer_id}/query"
    bbox_str = f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}"
    
    params = {
        'f': 'geojson',
        'geometry': bbox_str,
        'geometryType': 'esriGeometryEnvelope',
        'inSR': '3857',      # Input BBox is in Mercator
        'outSR': '3857',     # Output coordinates in Mercator
        'spatialRel': 'esriSpatialRelIntersects',
        'outFields': '*',
        'returnGeometry': 'true'
    }
    
    # Cache Key
    cache_key = f"{endpoint}_{json.dumps(params, sort_keys=True)}"
    cache_path = _get_cache_path(cache_key)

    if use_cache and os.path.exists(cache_path):
        logger.info(f"   📦 Using Cached ArcGIS Data (Layer {layer_id})")
        with open(cache_path, 'r') as f:
            return json.load(f)

    session = get_session()
    try:
        r = session.get(endpoint, params=params, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        
        if use_cache:
            with open(cache_path, 'w') as f:
                json.dump(data, f)
        
        return data
        
    except Exception as e:
        logger.error(f"   ❌ ArcGIS Vector Query Failed: {e}")
        return None

def fetch_image(url, params, timeout=45, use_cache=True):
    """
    Robust image fetcher for USGS/ArcGIS servers.
    Handles caching of binary image data.
    
    Args:
        url (str): The base endpoint URL.
        params (dict): Query parameters (bbox, size, format).
        
    Returns:
        PIL.Image: The downloaded image object, or None if failed.
    """
    # Create a stable cache key from the sorted params
    cache_key = f"{url}_{json.dumps(params, sort_keys=True)}"
    # Add .bin suffix to avoid collision with JSON cache files
    cache_path = _get_cache_path(cache_key) + ".bin"

    if use_cache and os.path.exists(cache_path):
        try:
            return Image.open(cache_path)
        except Exception:
            # Corrupt cache file, delete and retry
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