"""
@file scripts/baking/geometry.py
@stamp 2026-01-23T21:30:00+08:00
@architectural-role Geometry Orchestrator
@description Coordinates the transformation of raw OSM data into binary assets.
             Delegates to sub-modules for Clipping, Classification, and Meshing.
             Implements "Micro-Cover" logic: inflates linear vegetation vectors 
             (hedges, tree rows) into physical 3D geometry using Config parameters.
@core-principles
  1. ORCHESTRATION ONLY: Contains logic flow, not math. Delegates implementation details.
  2. CONFIG DRIVEN: Uses scripts/config.py for vegetation dimensions and IDs.
  3. METADATA ENRICHMENT: Prepares the geometric metadata required for the Rubble system.
@api-declaration
  - process_tile(raw_buildings, raw_vegetation, tile_bounds) -> (bytes, list)
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import math
import sys
import os
from shapely.geometry import LineString, Polygon

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from .geom import clipping, classification, meshing

def process_tile(raw_buildings, raw_vegetation, tile_bounds):
    """
    Orchestrates the geometry pipeline for a single map tile.

    Args:
        raw_buildings (list): List of raw building dicts from the fetcher.
        raw_vegetation (list): List of raw vegetation dicts (hedges, tree_rows).
        tile_bounds (tuple): (min_x, min_z, max_x, max_z) of the active tile.

    Returns:
        tuple: (vertex_buffer (bytearray), index_list (list[dict]))
               vertex_buffer: The raw binary payload for buildings.bin
               index_list: Metadata for building_index.bin and rubble generation.
    """
    vertex_buffer = bytearray()
    index_list = []
    
    # Local Tile Building ID counter (resets to 0 per tile as per Spec A5)
    local_id = 0
    
    # --- 1. PROCESS BUILDINGS ---
    for rb in raw_buildings:
        # A. Spatial Filtering & Clipping
        fragments = clipping.clip_building_to_tile(rb['pts'], tile_bounds)
        
        if not fragments:
            continue
            
        # B. Attribute Classification
        # Now uses Config internally via classification.py
        b_type, height = classification.get_building_attributes(rb['tags'])
        
        # C. Mesh & Index
        _process_fragments(fragments, b_type, height, local_id, vertex_buffer, index_list)
        local_id += 1

    # --- 2. PROCESS VEGETATION (Micro-Cover) ---
    # Load Config Constants for Micro-Cover
    veg_type_id = config.BUILDING_TYPES['VEGETATION']
    veg_height = config.MICRO_COVER['HEIGHT_M']
    veg_width = config.MICRO_COVER['WIDTH_M']

    for rv in raw_vegetation:
        raw_pts = rv['pts']
        if not raw_pts or len(raw_pts) < 2:
            continue
            
        # A. Geometry Inflation (Line -> Polygon)
        # Check if it's a closed loop (Area) or a LineString (Linear)
        is_closed = (raw_pts[0] == raw_pts[-1])
        
        shapes_to_clip = []
        
        if is_closed and len(raw_pts) >= 4:
            # It's already a polygon (e.g. scrub area)
            shapes_to_clip.append(Polygon(raw_pts))
        else:
            # It's linear (hedge/tree_row). Buffer it to create volume.
            # Buffer radius creates thickness (Total width = radius * 2).
            # cap_style=2 (Flat), join_style=2 (Mitre) for boxy, low-poly shapes
            line = LineString(raw_pts)
            buffered = line.buffer(veg_width, cap_style=2, join_style=2) 
            
            if buffered.geom_type == 'Polygon':
                shapes_to_clip.append(buffered)
            elif buffered.geom_type == 'MultiPolygon':
                shapes_to_clip.extend(buffered.geoms)
                
        # B. Clipping & Processing
        for shape in shapes_to_clip:
            if shape.is_empty: continue
            
            # Extract exterior ring for clipping utility
            pts = list(shape.exterior.coords)
            
            # Clip to tile bounds
            fragments = clipping.clip_building_to_tile(pts, tile_bounds)
            
            if not fragments: 
                continue
                
            # Mesh with Vegetation attributes
            # These will be baked into the physics bin, allowing units to collide with hedges.
            _process_fragments(
                fragments, 
                veg_type_id, 
                veg_height, 
                local_id, 
                vertex_buffer, 
                index_list
            )
            local_id += 1
            
    return vertex_buffer, index_list

def _process_fragments(fragments, b_type, height, b_id, vertex_buffer, index_list):
    """
    Helper to mesh a list of polygon fragments and update the index.
    """
    for piece in fragments:
        # Calculate sector grid params for this specific building instance
        p_min_x, p_min_z, p_max_x, p_max_z = piece.bounds
        width = max(1.0, p_max_x - p_min_x)
        depth = max(1.0, p_max_z - p_min_z)
        sector_params = (p_min_x, p_min_z, width, depth)
        
        # Mesh Generation
        verts = meshing.generate_mesh(piece, height, b_type, b_id, sector_params)
        
        if not verts:
            continue
        
        # Index Construction
        vertex_count = len(verts)
        # VERTEX_STRIDE is imported via meshing but we calculate index logic here
        start_vertex_idx = len(vertex_buffer) // meshing.VERTEX_STRIDE
        
        meta = {
            'id': b_id,
            'center_x': (p_min_x + p_max_x) / 2.0,
            'center_z': (p_min_z + p_max_z) / 2.0,
            'radius': math.sqrt(width*width + depth*depth) / 2.0,
            'type': b_type,
            'health': int(piece.area * 2), # Health proportional to footprint area
            'vertex_count': vertex_count,
            'start_vertex': start_vertex_idx,
            'bounds': (p_min_x, p_min_z, p_max_x, p_max_z), 
            'area': piece.area,
            'pts': list(piece.exterior.coords) 
        }
        
        # Accumulate
        for v in verts:
            vertex_buffer.extend(v)
        
        index_list.append(meta)