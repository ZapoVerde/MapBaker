"""
@file scripts/config.py
@stamp 2026-01-23T21:45:00+08:00
@architectural-role Configuration
@description Centralized engine-wide constants for theatre asset generation. 
             Defines Visual Palette, NLCD Thresholds, Infrastructure Styles, 
             Physical Analysis constants, Building Classification, Procedural Geometry,
             AND Destruction Generation rules.
@core-principles
  1. SINGLE SOURCE OF TRUTH: Defines visuals, logic, and game balance constants.
  2. NO LEGACY GHOSTS: Deprecated zoom levels and tile sizes have been pruned.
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
TEXTURE_SIZE = 2048        # Physics (heightmap_global.bin) & Logic (data.png)
VISUAL_TEXTURE_SIZE = 4096 # Visual Monolith (monolith.png)

# --- TERRAIN ANALYSIS CONFIG ---
TERRAIN_ANALYSIS = {
    'METERS_PER_PIXEL_Z18': 0.6,
    'DITCH_THRESHOLD': 0.8,
    'RIDGE_THRESHOLD': 1.2,
    'KERNEL_SIZE': 9
}

# --- BUILDING CLASSIFICATION ---
BUILDING_TYPES = {
    'RESIDENTIAL': 0, 
    'INDUSTRIAL': 1,  
    'COMMERCIAL': 2,  
    'CIVIC': 3,       
    'TOWER': 4,       
    'VEGETATION': 5   
}

BUILDING_HEIGHTS = {
    'DEFAULT': 6.0,
    'LEVEL_M': 3.5,
    'INDUSTRIAL': 8.0,
    'COMMERCIAL': 12.0,
    'CIVIC': 15.0,
    'TOWER': 40.0,
    'MIN_CLAMP': 2.0
}

# --- MICRO-COVER (PROCEDURAL GEOMETRY) ---
MICRO_COVER = {
    'HEIGHT_M': 2.5,  # Height of generated hedge geometry
    'WIDTH_M': 1.5    # Radius of buffer (Total width = 3.0m)
}

# --- DESTRUCTION (RUBBLE GENERATION) ---
# Controls the density and placement of pre-baked debris fields.
DESTRUCTION = {
    'DENSITY_FACTOR': 20.0, # One debris slot per 20m² of footprint
    'MIN_SLOTS': 1,         # Minimum chunks per building
    'MAX_SLOTS': 20,        # Maximum chunks per building (Performance cap)
    'MAX_ATTEMPTS': 10      # Rejection sampling multiplier
}

# --- VISUAL PALETTE (A3 Spec) ---
PALETTE = {
    'PAPER_TAN':      (224, 216, 200),
    'TACTICAL_GREEN': (70, 100, 70),
    'FARMLAND_GOLD':  (210, 195, 140),
    'URBAN_GREY':     (140, 140, 150),
    'WATER_BLUE':     (141, 168, 196),
    'ROAD_GREY':      (80, 80, 80),
    'INK_BLACK':      (0, 0, 0),
}

# --- NLCD CLASSIFICATION THRESHOLDS (OpenCV HSV) ---
NLCD_THRESHOLDS = {
    'FOREST': {
        'LOWER': np.array([60, 20, 20]),
        'UPPER': np.array([140, 255, 255])
    },
    'FARMLAND': {
        'LOWER': np.array([15, 20, 20]),
        'UPPER': np.array([55, 255, 255])
    },
    'URBAN': {
        'LOWER_A': np.array([0, 10, 20]),
        'UPPER_A': np.array([10, 255, 255]),
        'LOWER_B': np.array([150, 10, 20]),
        'UPPER_B': np.array([179, 255, 255])
    }
}

# --- INFRASTRUCTURE STYLES (Visuals) ---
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
SAT_FILENAME = 'monolith.jpg'
TOPO_FILENAME = 'topo-monolith.jpg'
VECTORS_FILENAME = 'vectors.json'
LANDCLASS_FILENAME = 'landclass.json'

# R2 Storage
R2_BUCKET_NAME = "grid-salvo-maps"