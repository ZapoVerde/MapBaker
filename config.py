"""
@file scripts/config.py
@stamp 2025-12-21T17:25:00Z
@architectural-role Configuration
@description Centralized engine-wide constants for theatre asset generation. Defines the Integer Zoom stack, Road Styling parameters for rasterization, and global resolution levers.
@core-principles
1. IS the source of truth for global engine constants and standard file naming conventions.
2. MUST NOT contain theatre-specific origin or spatial boundary data.
3. DELEGATES theatre identity and projection parameters to the manifest.json Primary Source of Truth (PSOT).
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import os

# --- GLOBAL ENGINE CALIBRATION ---

# Vertical headroom in meters.
# Used as the denominator for 16-bit I;16 normalization (0 - 65535).
# A value of 4000.0 allows for high-altitude peaks without clipping.
MAX_ENGINE_HEIGHT = 4000.0 

# --- RESOLUTION STANDARDS ---

# 1. Standard Web Mercator Tile Size
TILE_SIZE = 256

# 2. Physical Simulation Resolution (Heightmap)
# Calibrated for BitECS memory footprint and TerrainScanner CPU efficiency.
# NOW GENERATED AS A 16-BIT BINARY FILE (2048x2048x2 bytes = 8MB).
TEXTURE_SIZE = 2048

# 3. Visual Foundation Resolution (Monoliths)
# 4096px = ~24m/pixel at 100km scale; ensures sub-meter precision at 600x zoom.
VISUAL_TEXTURE_SIZE = 4096

# 4. Standard Operational Zoom
# The default zoom level for Satellite JIT tiles.
SAT_ZOOM_LEVEL = 13

# 5. Integer Zoom Stack (The Integer Lock)
# The pipeline bakes tiles specifically for these zoom levels to ensure 1:1 pixel mapping.
# Interpolation between these levels is forbidden in the view layer to prevent blur.
ZOOM_LEVELS = [13, 14, 15, 16, 17]

# --- BAKED INFRASTRUCTURE STYLES ---

# "Google Maps" style road definition for rasterization.
# Widths are in meters. Colors are RGB tuples.
ROAD_STYLES = {
    'motorways':   {'w': 14.0, 'fill': (248, 193, 75),  'case': (219, 169, 64)}, # Orange
    'primaries':   {'w': 12.0, 'fill': (255, 255, 255), 'case': (190, 190, 190)}, # White/Grey
    'secondaries': {'w': 9.0,  'fill': (255, 255, 255), 'case': (200, 200, 200)}, # White
    'residential': {'w': 7.0,  'fill': (255, 255, 255), 'case': (210, 210, 210)}, # White
    'tracks':      {'w': 3.0,  'fill': (255, 255, 255), 'case': (180, 180, 180)}, # Narrow
}

# --- VIEW LAYER CONSTANTS (Reference) ---

# Fog settings for Action Mode (30-degree tilt)
# These values are used to tune the 'fog' distance in the baking process if needed,
# or as a reference for the frontend R3F scene.
FOG_CONFIG = {
    'color': '#87CEEB', # Sky Blue
    'density': 0.000025 # Exponential fog density
}

# --- PATH & NAMESPACE PROTOCOLS ---

PROJECT_ROOT = os.getcwd()

# Directory relative to project root for all generated assets
THEATRE_ASSETS_ROOT = "public/assets/theatres"

# Standardized Filenames for the 2.5D Engine (Internal Theatre Folder)
MANIFEST_FILENAME = 'manifest.json'
HEIGHT_FILENAME = 'heightmap.bin' # Raw 16-bit binary (Uint16 Array)
LOGIC_FILENAME = 'data.png'      # RGB Strategic Splat Map
SAT_FILENAME = 'monolith.jpg'    # Foundation visual layer
TOPO_FILENAME = 'topo-monolith.jpg' # Foundation topographic layer
VECTORS_FILENAME = 'vectors.json' # 2.5D Tactical Objects
LANDCLASS_FILENAME = 'landclass.json' # Build-time area definitions
# R2 Storage Configuration
R2_BUCKET_NAME = "grid-salvo-maps"