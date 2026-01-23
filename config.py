"""
@file scripts/config.py
@stamp 2026-01-23T23:50:00+08:00
@architectural-role Configuration
@description Centralized engine-wide constants.
             Updated NLCD Thresholds to distinctively separate Water from Forest.
             NLCD Class 11 (Water) is Blue (~120 Hue).
             NLCD Class 41-43 (Forest) is Green (~60 Hue).
@core-principles
  1. SINGLE SOURCE OF TRUTH: Defines visuals, logic, and game balance constants.
  2. NLCD AUTHORITY: Uses pixel data for Ocean/Water definition instead of vectors.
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
DESTRUCTION = {
    'DENSITY_FACTOR': 20.0,
    'MIN_SLOTS': 1,
    'MAX_SLOTS': 20,
    'MAX_ATTEMPTS': 10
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
# OpenCV H: 0-179, S: 0-255, V: 0-255
# Green ~ 60, Blue ~ 120, Yellow ~ 30, Red ~ 0/180
NLCD_THRESHOLDS = {
    'WATER': {
        # Blue (NLCD 11 Open Water + 90/95 Wetlands)
        'LOWER': np.array([95, 40, 40]),
        'UPPER': np.array([145, 255, 255])
    },
    'FOREST': {
        # Green (NLCD 41/42/43 Deciduous/Evergreen/Mixed)
        # Tightened to exclude Blue (Water) and Yellow (Farm)
        'LOWER': np.array([35, 20, 20]),
        'UPPER': np.array([90, 255, 255])
    },
    'FARMLAND': {
        # Yellow/Orange (NLCD 81/82 Pasture/Crops)
        'LOWER': np.array([15, 20, 20]),
        'UPPER': np.array([34, 255, 255])
    },
    'URBAN': {
        # Red/Pink (NLCD 21-24 Developed)
        'LOWER_A': np.array([0, 10, 20]),
        'UPPER_A': np.array([14, 255, 255]),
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