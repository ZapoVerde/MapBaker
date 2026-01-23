"""
@file scripts/config.py
@stamp 2026-01-23T20:30:00+08:00
@architectural-role Configuration
@description Centralized engine-wide constants for theatre asset generation. 
             Defines Visual Palette, NLCD Thresholds, Infrastructure Styles, AND Physical Analysis constants.
             Serves as the Single Source of Truth for "What a map looks like" and "How terrain is interpreted".
@core-principles
  1. SINGLE SOURCE OF TRUTH: Defines visuals and logic thresholds in one place to prevent drift.
  2. GLOBAL CONSTANTS: Must NOT contain theatre-specific data.
  3. STYLE & PHYSICS AUTHORITY: Dictates the "Sim-Cade" aesthetic and physical traversal rules.
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import os
import numpy as np

# --- GLOBAL ENGINE CALIBRATION ---
MAX_ENGINE_HEIGHT = 4000.0 

# --- RESOLUTION STANDARDS ---
TILE_SIZE = 256
TEXTURE_SIZE = 2048 # Physics/Logic (2k)
VISUAL_TEXTURE_SIZE = 4096 # Monolith (4k)
SAT_ZOOM_LEVEL = 13
ZOOM_LEVELS = [13, 14, 15, 16, 17]

# --- TERRAIN ANALYSIS CONFIG (New) ---
# Defines the physical interpretation of the Z18 heightmap data.
TERRAIN_ANALYSIS = {
    'METERS_PER_PIXEL_Z18': 0.6, # The resolution we request from USGS
    'DITCH_THRESHOLD': 0.8,      # Meters depth to qualify as a ditch (Cover)
    'RIDGE_THRESHOLD': 1.2,      # Meters height to qualify as a berm/hedgerow (Cover)
    'KERNEL_SIZE': 9             # Convolution kernel size for high-pass filtering
}

# --- VISUAL PALETTE (A3 Spec) ---
# The "Sim-Cade" Aesthetic
PALETTE = {
    'PAPER_TAN':      (224, 216, 200), # #E0D8C8 - Base Ground
    'TACTICAL_GREEN': (70, 100, 70),   # #466446 - Forest
    'FARMLAND_GOLD':  (210, 195, 140), # #D2C38C - Agriculture
    'URBAN_GREY':     (140, 140, 150), # #8C8C96 - Urban
    'WATER_BLUE':     (141, 168, 196), # #8DA8C4 - Water
    'ROAD_GREY':      (80, 80, 80),    # #505050 - Roads
    'INK_BLACK':      (0, 0, 0),       # Ditches/Lines
}

# --- NLCD CLASSIFICATION THRESHOLDS (OpenCV HSV) ---
# Used to segment the WMS imagery into logical layers.
# OpenCV H: 0-179, S: 0-255, V: 0-255
NLCD_THRESHOLDS = {
    'FOREST': {
        # Strict Green (Excludes yellow pasture)
        'LOWER': np.array([60, 20, 20]),
        'UPPER': np.array([140, 255, 255])
    },
    'FARMLAND': {
        # Yellow/Orange/Lime
        'LOWER': np.array([15, 20, 20]),
        'UPPER': np.array([55, 255, 255])
    },
    'URBAN': {
        # Red/Pink/Purple (Two ranges due to Hue wrapping)
        'LOWER_A': np.array([0, 10, 20]),
        'UPPER_A': np.array([10, 255, 255]),
        'LOWER_B': np.array([150, 10, 20]),
        'UPPER_B': np.array([179, 255, 255])
    }
}

# --- INFRASTRUCTURE STYLES (Visuals) ---
# Widths are in pixels relative to 4096px global map.
VISUAL_STYLES = {
    'water': {
        'river':   {'width': 4, 'color': PALETTE['WATER_BLUE']},
        'canal':   {'width': 2, 'color': PALETTE['WATER_BLUE']},
        'stream':  {'width': 1, 'color': PALETTE['WATER_BLUE']},
        'default': {'width': 1, 'color': PALETTE['WATER_BLUE']}
    },
    'road': {
        'motorway':    {'width': 6, 'color': PALETTE['ROAD_GREY']},
        'trunk':       {'width': 6, 'color': PALETTE['ROAD_GREY']},
        'primary':     {'width': 5, 'color': PALETTE['ROAD_GREY']},
        'secondary':   {'width': 5, 'color': PALETTE['ROAD_GREY']},
        'tertiary':    {'width': 3, 'color': PALETTE['ROAD_GREY']},
        'residential': {'width': 3, 'color': PALETTE['ROAD_GREY']},
        'track':       {'width': 2, 'color': PALETTE['ROAD_GREY']},
        'service':     {'width': 2, 'color': PALETTE['ROAD_GREY']},
        'default':     {'width': 2, 'color': PALETTE['ROAD_GREY']}
    }
}

# --- PATH & NAMESPACE PROTOCOLS ---
PROJECT_ROOT = os.getcwd()
THEATRE_ASSETS_ROOT = "public/assets/theatres"
MANIFEST_FILENAME = 'manifest.json'
HEIGHT_FILENAME = 'heightmap.bin'
LOGIC_FILENAME = 'data.png'
SAT_FILENAME = 'monolith.jpg' # Legacy fallback name, usually png now
TOPO_FILENAME = 'topo-monolith.jpg'
VECTORS_FILENAME = 'vectors.json'
LANDCLASS_FILENAME = 'landclass.json'

# R2 Storage
R2_BUCKET_NAME = "grid-salvo-maps"