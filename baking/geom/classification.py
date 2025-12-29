"""
@file scripts/baking/geom/classification.py
@stamp 2025-12-24T22:45:00Z
@architectural-role Geometry Sub-System
@description Decodes OSM tags into game-ready attributes.
             Responsible for mapping string-based tags (building=industrial)
             to numeric Type IDs and parsing fuzzy height strings into meters.
@core-principles
1. DETERMINISTIC MAPPING: Explicitly maps known OSM values to Type IDs.
2. ROBUST PARSING: Handles messy height strings (e.g., "12m", "3 stories").
3. FALLBACKS: Provides sensible defaults for missing data.
"""

# --- GAME ENGINE CONSTANTS ---
# Must match A5 Spec and Shader definitions
TYPE_RESIDENTIAL = 0  # Texture Atlas Row 0
TYPE_INDUSTRIAL  = 1  # Texture Atlas Row 1
TYPE_COMMERCIAL  = 2  # Texture Atlas Row 2
TYPE_CIVIC       = 3  # Texture Atlas Row 3
TYPE_TOWER       = 4  # Texture Atlas Row 4 (Glass/Highrise)

# Heuristics
DEFAULT_HEIGHT = 6.0
LEVEL_HEIGHT_M = 3.5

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
    
    # Default to Residential (0)
    b_type = TYPE_RESIDENTIAL
    
    # Classification Logic
    if b_type_str in ['industrial', 'warehouse', 'factory', 'storage', 'garages']:
        b_type = TYPE_INDUSTRIAL
    elif b_type_str in ['commercial', 'office', 'retail', 'supermarket', 'kiosk']:
        b_type = TYPE_COMMERCIAL
    elif b_type_str in ['civic', 'public', 'government', 'school', 'hospital', 'university', 'church', 'train_station']:
        b_type = TYPE_CIVIC
    elif b_type_str in ['apartments', 'hotel', 'skyscraper', 'dormitory']:
        b_type = TYPE_TOWER

    # 2. Determine Height
    height = DEFAULT_HEIGHT

    # Update default height based on type if no explicit tag exists
    if b_type == TYPE_INDUSTRIAL: height = 8.0
    elif b_type == TYPE_COMMERCIAL: height = 12.0
    elif b_type == TYPE_CIVIC: height = 15.0
    elif b_type == TYPE_TOWER: height = 40.0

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
            
    # Try 'building:levels' tag (Override type heuristic if present, but 'height' tag wins if both exist)
    elif 'building:levels' in tags:
        raw_val = tags['building:levels']
        try:
            levels = float(raw_val)
            height = levels * LEVEL_HEIGHT_M
        except ValueError:
            pass

    # Safety Clamp (Minimum 2m to prevent Z-fighting or zero-height geometry)
    height = max(2.0, height)

    return b_type, height