"""
@file scripts/baking/geometry.py
@stamp 2025-12-24T23:00:00Z
@architectural-role Geometry Orchestrator
@description Coordinates the transformation of raw OSM data into binary assets.
             Delegates to sub-modules for Clipping, Classification, and Meshing.
@core-principles
1. ORCHESTRATION ONLY: Contains logic flow, not math. Delegates implementation details.
2. STATELESS PROCESSING: Processes a single tile's worth of data and returns the result.
3. METADATA ENRICHMENT: Prepares the geometric metadata required for the Rubble system.
"""

import math
from .geom import clipping, classification, meshing

def process_tile(raw_buildings, tile_bounds):
    """
    Orchestrates the geometry pipeline for a single map tile.

    Args:
        raw_buildings (list): List of raw building dicts from the fetcher.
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
    
    for rb in raw_buildings:
        # 1. Spatial Filtering & Clipping
        # Returns a list of valid Shapely Polygons (handling MultiPolygons/fragments internally)
        fragments = clipping.clip_building_to_tile(rb['pts'], tile_bounds)
        
        if not fragments:
            continue
            
        # 2. Attribute Classification
        # We classify the *source* building once, applying it to all fragments
        b_type, height = classification.get_building_attributes(rb['tags'])
        
        # 3. Process Fragments
        for piece in fragments:
            # Calculate sector grid params for this specific building instance
            # This is used to calculate the 0-63 Sector ID for vertex attributes
            p_min_x, p_min_z, p_max_x, p_max_z = piece.bounds
            width = max(1.0, p_max_x - p_min_x)
            depth = max(1.0, p_max_z - p_min_z)
            sector_params = (p_min_x, p_min_z, width, depth)
            
            # 4. Mesh Generation
            # Returns a list of packed byte strings (one per vertex)
            verts = meshing.generate_mesh(piece, height, b_type, local_id, sector_params)
            
            if not verts:
                continue
            
            # 5. Index Construction
            # Calculate offsets for the Index file
            vertex_count = len(verts)
            # start_vertex is the Index Count (number of vertices), NOT byte offset
            start_vertex_idx = len(vertex_buffer) // meshing.VERTEX_STRIDE
            
            meta = {
                'id': local_id,
                # Centroid for runtime sorting/culling
                'center_x': (p_min_x + p_max_x) / 2.0,
                'center_z': (p_min_z + p_max_z) / 2.0,
                'radius': math.sqrt(width*width + depth*depth) / 2.0,
                
                # Gameplay attributes
                'type': b_type,
                'health': int(piece.area * 2), # Simple gameplay formula
                
                # Renderer lookups
                'vertex_count': vertex_count,
                'start_vertex': start_vertex_idx,
                
                # Data required by Rubble Generator (Subsequent pipeline step)
                'bounds': (p_min_x, p_min_z, p_max_x, p_max_z), 
                'area': piece.area,
                'pts': list(piece.exterior.coords) 
            }
            
            # 6. Accumulate
            for v in verts:
                vertex_buffer.extend(v)
            
            index_list.append(meta)
            local_id += 1
            
    return vertex_buffer, index_list