"""
@file scripts/bake_assets.py
@stamp 2026-01-23T13:30:00+08:00
@architectural-role Master Orchestrator
@description The Command Line Interface for the Asset Pipeline.
             Coordinating Phase 2 (Foundation), Phase 3 (Transient Analysis), 
             and Phase 4 (Bundling) to produce the final runtime assets.
             Updated to support Spatial Indexing and processing of Micro-Cover (Vegetation).
@core-principles
  1. SECTOR MATRIX: Processes the theatre in 'Z16 Grid' chunks defined by theatre_lib.
  2. SPATIAL BINNING: Pre-sorts vectors (Buildings, Roads, Vegetation) into grid tiles.
  3. SPARSE OPTIMIZATION: Only generates bundles for tiles containing content.
@api-declaration
  - main()
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem, memory]
    external_io: [file_read, file_write, https_apis]
"""

import os
import sys
import argparse
import shutil
import logging
import math

# Ensure local libs are importable
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import theatre_lib as lib
import fetch_foundation
from baking import validator, analysis, geometry, rubble, packer, bundler, fetcher

def world_to_grid(val, half_size, tile_size):
    """Converts a world meter coordinate to a 0-based grid index."""
    # World: -Half to +Half. Grid: 0 to 83.
    # index = floor((val + half) / size)
    return int(math.floor((val + half_size) / tile_size))

def spatial_index_vectors(vectors, grid_divisions, theatre_size):
    """
    Bins vector objects into the Z16 grid.
    Returns a dict: {(tx, ty): {'buildings': [], 'roads': [], 'vegetation': []}}
    """
    lib.logger.info("   🗂️  Building Spatial Index...")
    index = {}
    
    half = theatre_size / 2.0
    tile_size = theatre_size / grid_divisions
    
    def add_items(item_list, key):
        count = 0
        for item in item_list:
            # Calculate Bbox of the item
            xs = [p[0] for p in item['pts']]
            zs = [p[1] for p in item['pts']]
            min_x, max_x = min(xs), max(xs)
            min_z, max_z = min(zs), max(zs)
            
            # Convert to Grid Ranges
            min_tx = max(0, world_to_grid(min_x, half, tile_size))
            max_tx = min(grid_divisions - 1, world_to_grid(max_x, half, tile_size))
            min_ty = max(0, world_to_grid(min_z, half, tile_size))
            max_ty = min(grid_divisions - 1, world_to_grid(max_z, half, tile_size))
            
            # Add to all overlapping tiles
            for ty in range(min_ty, max_ty + 1):
                for tx in range(min_tx, max_tx + 1):
                    if (tx, ty) not in index:
                        index[(tx, ty)] = {'buildings': [], 'roads': [], 'vegetation': []}
                    index[(tx, ty)][key].append(item)
            count += 1
        return count

    b_count = add_items(vectors.get('buildings', []), 'buildings')
    r_count = add_items(vectors.get('roads', []), 'roads')
    v_count = add_items(vectors.get('vegetation', []), 'vegetation')
    
    lib.logger.info(f"      Mapped {b_count} buildings, {v_count} veg, {r_count} roads to grid.")
    return index

def run_pipeline(args):
    tid = args.theatre_id
    
    # 1. Load Manifest & Init Logging
    try:
        manifest = lib.load_manifest(tid)
    except Exception as e:
        lib.logger.error(f"FATAL: {e}")
        return

    lib.logger.info(f"🔨 Starting Build Pipeline for '{manifest['name']}' ({tid})")
    
    # 2. Gate 1: Math Validation (A13)
    if not args.skip_math:
        try:
            validator.validate_projection_math(manifest['origin']['lat'], manifest['origin']['lon'])
        except RuntimeError as e:
            lib.logger.critical(f"🛑 MATH FAILURE: {e}")
            sys.exit(1)

    # 3. Phase 2: Foundation (A13 Gate 0)
    fetch_foundation.fetch_foundation(tid, upload=args.upload, validate_math=False)

    # 4. Ingest Vectors
    lib.logger.info("   📥 Ingesting Vector Data...")
    raw_vectors = fetcher.fetch_vectors(manifest)
    
    # 5. Spatial Indexing
    grid_size = lib.Z16_GRID_DIVISIONS
    theatre_size = lib.THEATRE_SIZE_M
    grid_index = spatial_index_vectors(raw_vectors, grid_size, theatre_size)

    # 6. Determine Workload
    work_queue = []
    
    if args.sector == 'center':
        center = grid_size // 2
        # Expand slightly to ensure we hit something
        rng = range(center - 2, center + 2)
        for y in rng:
            for x in rng:
                work_queue.append((x, y))
        lib.logger.info(f"   🎯 Target: Center Sector ({len(work_queue)} tiles)")
        
    elif args.sector == 'full':
        for y in range(grid_size):
            for x in range(grid_size):
                work_queue.append((x, y))
        lib.logger.info(f"   🌍 Target: Full Theatre ({len(work_queue)} tiles)")
        
    else:
        try:
            tx, ty = map(int, args.sector.split('_'))
            work_queue.append((tx, ty))
        except ValueError:
            lib.logger.error("Invalid sector format.")
            return

    # 7. Execute Loop
    base_dir = manifest['base_path']
    bundle_dir = os.path.join(base_dir, "bundles", "composite", "16")
    os.makedirs(bundle_dir, exist_ok=True)
    
    processed_count = 0
    skipped_count = 0
    
    for tx, ty in work_queue:
        tile_id = f"{tx}_{ty}"
        pak_path = os.path.join(bundle_dir, f"{tile_id}.pak")
        
        # Check Spatial Index for Content
        tile_vectors = grid_index.get((tx, ty))
        
        # Sparse Optimization: Only build if we have data
        has_content = tile_vectors is not None and (
            len(tile_vectors['buildings']) > 0 or 
            len(tile_vectors['roads']) > 0 or
            len(tile_vectors['vegetation']) > 0
        )
        
        if not has_content:
            skipped_count += 1
            continue

        # Incremental Skip (File exists check)
        if not args.force and os.path.exists(pak_path):
            if args.validate_existing:
                if validator.validate_binary_header(pak_path, b'GSALVPAK'):
                    continue
            else:
                continue

        lib.logger.info(f"   ⚙️  Processing Tile [{tile_id}] (B:{len(tile_vectors['buildings'])}, V:{len(tile_vectors['vegetation'])})...")
        
        # A. Calculate Bounds
        bounds = lib.get_z16_tile_bounds(tx, ty) 
        
        # B. Transient Analysis (Phase 3) - Placeholder for future use
        # _hm_z18 = analysis.fetch_transient_sector(manifest, bounds)
        
        # C. Geometry Processing (Phase 3)
        temp_tile_dir = os.path.join(base_dir, "temp", tile_id)
        if os.path.exists(temp_tile_dir): shutil.rmtree(temp_tile_dir)
        os.makedirs(temp_tile_dir, exist_ok=True)
        
        # Clip & Mesh
        # Updated to pass vegetation list
        v_buf, idx_meta = geometry.process_tile(
            tile_vectors['buildings'], 
            tile_vectors['vegetation'], 
            bounds
        )
        
        # D. Asset Generation (Phase 4)
        # Always write the bins if we decided to bundle this sector
        packer.write_buildings_bin(os.path.join(temp_tile_dir, "buildings.bin"), v_buf)
        
        # Rubble generation uses the index_meta which now includes both buildings and vegetation
        r_buf = rubble.generate_rubble(idx_meta)
        packer.write_rubble_bin(os.path.join(temp_tile_dir, "rubble.bin"), r_buf)
        
        packer.write_index_bin(os.path.join(temp_tile_dir, "building_index.bin"), idx_meta)
        
        # E. Bundle
        success = bundler.pack_vector_bundle(temp_tile_dir, pak_path)
        
        if success:
            lib.logger.info(f"      📦 Bundled: {os.path.basename(pak_path)}")
            processed_count += 1
            if not validator.validate_binary_header(pak_path, b'GSALVPAK'):
                lib.logger.error(f"      ❌ CORRUPT BUNDLE: {pak_path}")
                os.remove(pak_path)
        
        # F. Cleanup
        if not args.preserve_transient:
            shutil.rmtree(temp_tile_dir)
            
    lib.logger.info(f"✨ Build Complete. Processed {processed_count} bundles. Skipped {skipped_count} empty sectors.")

def main():
    parser = argparse.ArgumentParser(description="Grid Salvo Asset Pipeline (Phase 5)")
    parser.add_argument("theatre_id", help="Theatre ID (e.g., krasnovia_gap)")
    
    parser.add_argument("--sector", default="center", 
                        help="Build Scope: 'center', 'full', or 'x_y'")
    
    parser.add_argument("--upload", action="store_true", help="Upload results to R2")
    parser.add_argument("--force", action="store_true", help="Rebuild existing bundles")
    parser.add_argument("--skip-math", action="store_true", help="Skip Gate 1 math validation")
    parser.add_argument("--preserve-transient", action="store_true", help="Keep temp files")
    parser.add_argument("--validate-existing", action="store_true", help="Check integrity")

    args = parser.parse_args()
    
    run_pipeline(args)

if __name__ == "__main__":
    main()