"""
@file scripts/baking/workload.py
@stamp 2026-01-24T19:30:00Z
@architectural-role Business Logic (Scheduling)
@description Determines the list of Z16 tiles to process.
             Now implements 'Radial Priority': Work queues are sorted by distance
             to the theatre center. This ensures the playable area (Golden Square)
             is baked and uploaded first, regardless of the build mode.
@core-principles
  1. COMPOSABLE LOGIC: Scope and Sharding are separate steps.
  2. RADIAL PRIORITY: Always process center-most tiles first for immediate testing.
@api-declaration
  - calculate_work_queue(args, grid_size) -> list[tuple]
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import logging
import math

logger = logging.getLogger("GridSalvo")

def calculate_work_queue(args, grid_size):
    """
    Determines which tiles to process based on CLI arguments.
    
    Args:
        args: Parsed argparse arguments.
        grid_size (int): The dimension of the Z16 grid (typically 84).
        
    Returns:
        list[tuple]: List of (tx, ty) tuples to process, sorted Center-Out.
    """
    candidates = []
    
    # --- STEP 1: DEFINE SCOPE (The "Where") ---
    
    # Mode A: Explicit Mega-Sector (Legacy)
    if hasattr(args, 'mega_sector') and args.mega_sector:
        try:
            col_idx, row_idx = map(int, args.mega_sector.split('_'))
            SECTOR_STRIDE = 17
            start_x = col_idx * SECTOR_STRIDE
            end_x = min((col_idx + 1) * SECTOR_STRIDE, grid_size)
            start_y = row_idx * SECTOR_STRIDE
            end_y = min((row_idx + 1) * SECTOR_STRIDE, grid_size)
            
            for y in range(start_y, end_y):
                for x in range(start_x, end_x):
                    candidates.append((x, y))
        except ValueError:
            pass

    # Mode B: Center Matrix (Legacy)
    elif hasattr(args, 'center_matrix') and args.center_matrix is not None:
        try:
            idx = int(args.center_matrix)
            center = grid_size // 2
            base_min = center - 2
            x_offset = 2 if (idx & 1) else 0
            y_offset = 2 if (idx & 2) else 0
            start_x = base_min + x_offset
            start_y = base_min + y_offset
            
            for y in range(start_y, start_y + 2):
                for x in range(start_x, start_x + 2):
                    candidates.append((x, y))
        except ValueError:
            pass

    # Mode C: Named Sectors
    elif args.sector == 'center':
        center = grid_size // 2
        rng = range(center - 2, center + 2)
        for y in rng:
            for x in rng:
                candidates.append((x, y))
                
    elif args.sector == 'full' or (not args.sector and not candidates):
        # Default to full grid
        for y in range(grid_size):
            for x in range(grid_size):
                candidates.append((x, y))
                
    elif args.sector and '_' in args.sector:
        try:
            tx, ty = map(int, args.sector.split('_'))
            candidates.append((tx, ty))
        except ValueError:
            pass

    # --- STEP 2: APPLY DISTRIBUTION (The "Who") ---
    
    final_queue = []
    
    if not candidates:
        return []

    # If Sharding is requested, filter the candidate list
    if hasattr(args, 'shard_id') and args.shard_id is not None:
        if not hasattr(args, 'shard_count') or not args.shard_count:
            logger.error("Must specify --shard-count when using --shard-id")
            return []
            
        shard_id = int(args.shard_id)
        shard_count = int(args.shard_count)
        
        # Round Robin Filter on the candidate list
        for i, tile in enumerate(candidates):
            if i % shard_count == shard_id:
                final_queue.append(tile)
        
        logger.info(f"   🃏 Shard {shard_id+1}/{shard_count}: Assigned {len(final_queue)} of {len(candidates)} tiles.")
    else:
        # No sharding
        final_queue = candidates
        logger.info(f"   🎯 Scope: {len(final_queue)} tiles.")

    # --- STEP 3: RADIAL SORT (The "Center First" Priority) ---
    # Sort the assigned tiles by distance to center.
    # This ensures that all workers prioritize the playable area immediately.
    
    center_x = grid_size / 2.0
    center_y = grid_size / 2.0
    
    def dist_sq(tile):
        return (tile[0] - center_x)**2 + (tile[1] - center_y)**2
        
    final_queue.sort(key=dist_sq)
    
    return final_queue