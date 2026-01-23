"""
@file scripts/baking/geom/classification.py
@stamp 2026-01-23T21:00:00+08:00
@architectural-role Geometry Sub-System
@description Decodes OSM tags into game-ready attributes using Config definitions.
             Responsible for mapping string-based tags (building=industrial)
             to numeric Type IDs defined in the Single Source of Truth.
@core-principles
  1. CONFIG DRIVEN: Uses scripts/config.py for all ID mappings and height heuristics.
  2. DETERMINISTIC MAPPING: Explicitly maps known OSM values to Type IDs.
  3. ROBUST PARSING: Handles messy height strings (e.g., "12m", "3 stories").
@api-declaration
  - get_building_attributes(tags: dict) -> tuple(int, float)
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import sys
import os

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import config

def get_building_attributes(tags):
    """
    Derives the visual Type ID and physical Height from OSM tags.

    Args:
        tags (dict): The dictionary of OSM tags (e.g., {'building': 'yes'}).

    Returns:
        tuple: (building_type_id (int), height_meters (float))
    """
    # 1. Determine Type
    b_type_str = tags.get('building', 'yes').lower()
    
    # Aliases to Config
    TYPES = config.BUILDING_TYPES
    HEIGHTS = config.BUILDING_HEIGHTS
    
    # Default to Residential
    b_type = TYPES['RESIDENTIAL']
    default_height_key = 'DEFAULT'
    
    # Classification Logic
    if b_type_str in ['industrial', 'warehouse', 'factory', 'storage', 'garages']:
        b_type = TYPES['INDUSTRIAL']
        default_height_key = 'INDUSTRIAL'
    elif b_type_str in ['commercial', 'office', 'retail', 'supermarket', 'kiosk']:
        b_type = TYPES['COMMERCIAL']
        default_height_key = 'COMMERCIAL'
    elif b_type_str in ['civic', 'public', 'government', 'school', 'hospital', 'university', 'church', 'train_station']:
        b_type = TYPES['CIVIC']
        default_height_key = 'CIVIC'
    elif b_type_str in ['apartments', 'hotel', 'skyscraper', 'dormitory']:
        b_type = TYPES['TOWER']
        default_height_key = 'TOWER'

    # 2. Determine Height
    # Start with the heuristic default for this type
    height = HEIGHTS.get(default_height_key, HEIGHTS['DEFAULT'])

    # Try explicit 'height' tag
    if 'height' in tags:
        raw_val = tags['height']
        try:
            # Clean string: "12 m", "12m", " 12 "
            clean_val = raw_val.lower().replace('m', '').replace(',', '.').strip()
            height = float(clean_val)
        except ValueError:
            # Pass on parse failure, stick to heuristic
            pass
            
    # Try 'building:levels' tag (Override heuristic, but 'height' tag wins if both exist)
    elif 'building:levels' in tags:
        raw_val = tags['building:levels']
        try:
            levels = float(raw_val)
            height = levels * HEIGHTS['LEVEL_M']
        except ValueError:
            pass

    # Safety Clamp
    height = max(HEIGHTS['MIN_CLAMP'], height)

    return b_type, height