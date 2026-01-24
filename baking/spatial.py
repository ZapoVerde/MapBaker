"""
@file scripts/baking/spatial.py
@stamp 2026-01-24T11:25:00Z
@architectural-role Business Logic (Spatial Hashing)
@description Performs Broad Phase spatial indexing of vector data.
             Bins global vector lists (Buildings, Roads, Vegetation) into the Z16 Grid
             so individual tile workers can retrieve only relevant geometry.
@core-principles
  1. OVERLAP HANDLING: Objects straddling tile boundaries are added to ALL intersected tiles.
  2. PERFORMANCE: Uses simple AABB (Axis-Aligned Bounding Box) logic for O(1) lookups later.
  3. ROBUSTNESS: Clamps grid indices to valid ranges to prevent out-of-bounds errors.
@api-declaration
  - index_vectors(vectors, grid_divisions, theatre_size) -> dict
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import math
import logging

logger = logging.getLogger("GridSalvo")

def _world_to_grid(val, half_size, tile_size):
    """
    Converts a world meter coordinate to a 0-based grid index.
    
    Args:
        val (float): Coordinate in meters.
        half_size (float): Half the theatre size (offset to center).
        tile_size (float): Size of one grid cell in meters.
    """
    return int(math.floor((val + half_size) / tile_size))

def index_vectors(vectors, grid_divisions, theatre_size):
    """
    Bins vector objects into the Z16 grid.
    
    Args:
        vectors (dict): Dictionary of vector lists {'buildings': [], ...}.
        grid_divisions (int): Number of tiles along one axis (e.g. 84).
        theatre_size (float): Total size of the theatre in meters (e.g. 100000.0).
        
    Returns:
        dict: A dictionary mapping tuple keys (tx, ty) to vector subsets:
              {(tx, ty): {'buildings': [], 'roads': [], 'vegetation': []}}
    """
    logger.info("   🗂️  Building Spatial Index...")
    index = {}
    
    half = theatre_size / 2.0
    tile_size = theatre_size / grid_divisions
    
    def add_items(item_list, category):
        count = 0
        for item in item_list:
            # Calculate AABB of the item
            # Item format is expected to be {'pts': [(x,z), ...], ...}
            xs = [p[0] for p in item['pts']]
            zs = [p[1] for p in item['pts']]
            
            if not xs or not zs:
                continue
                
            min_x, max_x = min(xs), max(xs)
            min_z, max_z = min(zs), max(zs)
            
            # Convert to Grid Ranges (Clamped)
            min_tx = max(0, _world_to_grid(min_x, half, tile_size))
            max_tx = min(grid_divisions - 1, _world_to_grid(max_x, half, tile_size))
            min_ty = max(0, _world_to_grid(min_z, half, tile_size))
            max_ty = min(grid_divisions - 1, _world_to_grid(max_z, half, tile_size))
            
            # Add to all overlapping tiles
            for ty in range(min_ty, max_ty + 1):
                for tx in range(min_tx, max_tx + 1):
                    key = (tx, ty)
                    if key not in index:
                        index[key] = {'buildings': [], 'roads': [], 'vegetation': []}
                    index[key][category].append(item)
            count += 1
        return count

    # Process each category
    b_count = add_items(vectors.get('buildings', []), 'buildings')
    r_count = add_items(vectors.get('roads', []), 'roads')
    v_count = add_items(vectors.get('vegetation', []), 'vegetation')
    
    logger.info(f"      Mapped {b_count} buildings, {v_count} veg, {r_count} roads to grid.")
    return index