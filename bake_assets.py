"""
@file bake_assets.py
@stamp 2026-01-24T21:00:00Z
@architectural-role Master Orchestrator
@description The Command Line Interface for the Asset Pipeline.
             Coordinates Phase 2 (Foundation), Phase 3 (Transient Analysis), 
             and Phase 4 (Bundling) to produce the final runtime assets.
             Supports 'Modulo Sharding' for balanced distributed builds.
@core-principles
  1. ORCHESTRATION ONLY: This file directs traffic; it does not contain business logic.
  2. MODULARITY: Relies on workload.py, inventory.py, and spatial.py for core algorithms.
  3. SPEC COMPLIANCE: Enforces A13 build protocols via the workload manager.
  4. CI RESILIENCE: Auto-hydrates manifest from source 'manifest.json' if missing in runtime.
@api-declaration
  - main()
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem, memory]
    external_io: [file_read, file_write, https_apis, aws_s3]
"""

import os
import sys
import argparse
import shutil
import numpy as np
from PIL import Image

# Ensure local libs are importable
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import theatre_lib as lib
import fetch_foundation
import uploader
from baking import (
    validator, geometry, rubble, packer, bundler, 
    fetcher, visuals, workload, inventory, spatial
)

def ensure_manifest_exists(tid):
    """
    CI Helper: If the runtime manifest (public/...) is missing,
    restore it from the source definition (data/manifests/...).
    This allows the pipeline to run in an ephemeral CI environment
    where 'public' does not exist in git.
    """
    runtime_path = os.path.join("public", "assets", "theatres", tid, "manifest.json")
    
    if os.path.exists(runtime_path):
        return # Already exists (Local dev or previously fetched)

    # CHANGE: Always look for 'manifest.json' in the source folder.
    # We do not use the ID in the filename anymore.
    filename = "manifest.json"
    
    # Priority 1: CI Environment / Repo Root
    # Path: ./data/manifests/manifest.json
    source_path = os.path.join("data", "manifests", filename)
    
    # Priority 2: Local Environment (running from project root)
    # Path: ./scripts/data/manifests/manifest.json
    if not os.path.exists(source_path):
        alt_source = os.path.join("scripts", "data", "manifests", filename)
        if os.path.exists(alt_source):
            source_path = alt_source
        else:
            # If neither exists, we truly can't proceed
            lib.logger.error(f"FATAL: Source manifest not found at {source_path} or {alt_source}")
            sys.exit(1)

    lib.logger.warning(f"⚠️  Runtime manifest missing. Hydrating from source: {source_path}")
    
    # Create the directory structure
    os.makedirs(os.path.dirname(runtime_path), exist_ok=True)
    
    # Copy the file
    try:
        shutil.copy2(source_path, runtime_path)
        lib.logger.info(f"✅ Restored manifest to {runtime_path}")
    except Exception as e:
        lib.logger.critical(f"🛑 Failed to restore manifest: {e}")
        sys.exit(1)

def run_pipeline(args):
    tid = args.theatre_id
    
    # 0. Pre-Flight: Ensure Manifest
    ensure_manifest_exists(tid)
    
    # 1. Load Manifest & Init Logging
    try:
        manifest = lib.load_manifest(tid)
    except Exception as e:
        lib.logger.critical(f"FATAL: {e}")
        sys.exit(1) # EXIT 1 ensures CI fails Red

    lib.logger.info(f"🔨 Starting Build Pipeline for '{manifest['name']}' ({tid})")
    
    # 2. Gate 1: Math Validation (A13)
    if not args.skip_math:
        try:
            validator.validate_projection_math(manifest['origin']['lat'], manifest['origin']['lon'])
        except RuntimeError as e:
            lib.logger.critical(f"🛑 MATH FAILURE: {e}")
            sys.exit(1)

    # 3. Phase 2: Foundation (A13 Gate 0)
    # Even in matrix/shard mode, we run this. It's idempotent and fast if files exist.
    try:
        fetch_foundation.fetch_foundation(tid, upload=args.upload, validate_math=False)
    except Exception as e:
        lib.logger.critical(f"🛑 FOUNDATION FAILURE: {e}")
        sys.exit(1)

    # 4. Ingest Vectors
    lib.logger.info("   📥 Ingesting Vector Data...")
    try:
        raw_vectors = fetcher.fetch_vectors(manifest)
    except Exception as e:
        lib.logger.critical(f"🛑 VECTOR FETCH FAILURE: {e}")
        sys.exit(1)
    
    # 5. Spatial Indexing (Delegated to spatial.py)
    grid_size = lib.Z16_GRID_DIVISIONS
    theatre_size = lib.THEATRE_SIZE_M
    grid_index = spatial.index_vectors(raw_vectors, grid_size, theatre_size)

    # 6. Load Global NLCD (For Visual Baking)
    nlcd_path = os.path.join(manifest['base_path'], "landcover_global.png")
    nlcd_img = None
    if os.path.exists(nlcd_path):
        lib.logger.info("   🎨 Loading Global NLCD for tile texturing...")
        nlcd_img = Image.open(nlcd_path).convert('RGB')
    else:
        lib.logger.warning("   ⚠️ Global NLCD missing. Tiles will lack vegetation color.")

    # 7. Determine Workload (Delegated to workload.py)
    work_queue = workload.calculate_work_queue(args, grid_size)
    if not work_queue:
        lib.logger.warning("   ⚠️  No tiles scheduled for processing.")
        return

    # 8. Check Remote State (Delegated to inventory.py)
    remote_existing = set()
    if args.check_cloud and not args.force:
        remote_existing = inventory.get_remote_bundle_list(tid)

    # 9. Execute Loop
    base_dir = manifest['base_path']
    bundle_dir = os.path.join(base_dir, "bundles", "composite", "16")
    os.makedirs(bundle_dir, exist_ok=True)
    
    # Initialize Uploader if needed
    s3_client = None
    if args.upload:
        try:
            s3_client = uploader.get_client()
        except Exception as e:
            lib.logger.error(f"Failed to init uploader: {e}")
            # We don't exit here, we might just bake locally
            
    processed_count = 0
    skipped_count = 0
    errors_count = 0
    
    for tx, ty in work_queue:
        try:
            tile_id = f"{tx}_{ty}"
            pak_filename = f"{tile_id}.pak"
            pak_path = os.path.join(bundle_dir, pak_filename)
            
            # A. Existence Check (Local & Cloud)
            # 1. Cloud Check
            if pak_filename in remote_existing:
                skipped_count += 1
                if skipped_count % 100 == 0:
                    lib.logger.info(f"   ⏩ Skipped {skipped_count} existing tiles on Cloud so far...")
                continue

            # 2. Local Check
            if not args.force and os.path.exists(pak_path):
                if args.validate_existing:
                    if validator.validate_binary_header(pak_path, b'GSALPAK'):
                        skipped_count += 1
                        continue
                else:
                    skipped_count += 1
                    continue

            # B. Content Check (Sparse Optimization)
            tile_vectors = grid_index.get((tx, ty))
            
            has_content = tile_vectors is not None and (
                len(tile_vectors['buildings']) > 0 or 
                len(tile_vectors['roads']) > 0 or
                len(tile_vectors['vegetation']) > 0
            )
            
            # If no vectors and we aren't forcing, skip empty tiles
            if not has_content and not args.force:
                skipped_count += 1
                continue

            lib.logger.info(f"   ⚙️  Processing Tile [{tile_id}]...")
            
            # C. Setup Temp Directory
            temp_tile_dir = os.path.join(base_dir, "temp", tile_id)
            if os.path.exists(temp_tile_dir): shutil.rmtree(temp_tile_dir)
            os.makedirs(temp_tile_dir, exist_ok=True)
            
            # D. Geometry Processing (Vectors)
            if tile_vectors is None:
                tile_vectors = {'buildings': [], 'roads': [], 'vegetation': []}

            bounds = lib.get_z16_tile_bounds(tx, ty) 
            
            v_buf, idx_meta = geometry.process_tile(
                tile_vectors['buildings'], 
                tile_vectors['vegetation'], 
                bounds
            )
            
            packer.write_buildings_bin(os.path.join(temp_tile_dir, "buildings.bin"), v_buf)
            r_buf = rubble.generate_rubble(idx_meta)
            packer.write_rubble_bin(os.path.join(temp_tile_dir, "rubble.bin"), r_buf)
            packer.write_index_bin(os.path.join(temp_tile_dir, "building_index.bin"), idx_meta)
            
            # E. Visual Baking (NLCD + Vectors)
            # Ideally, we fetch Z18 Height here. For optimization, using flat/None unless specific need.
            _hm_z18 = None 
            
            visual_img = visuals.render_tile(
                bounds, 
                _hm_z18, 
                tile_vectors, 
                nlcd_img, 
                (manifest['bounds']['minX'], manifest['bounds']['minZ'], manifest['bounds']['maxX'], manifest['bounds']['maxZ'])
            )
            
            visual_path = os.path.join(temp_tile_dir, "visual.webp")
            visual_img.save(visual_path, quality=85)
            
            # F. Physics Heightmap (Z16)
            height_path = os.path.join(temp_tile_dir, "heightmap.bin")
            dummy_height = np.zeros((513, 513), dtype=np.uint16)
            with open(height_path, 'wb') as f:
                f.write(dummy_height.tobytes())

            # G. Composite Bundle
            success = bundler.pack_composite_bundle(
                temp_tile_dir,
                visual_path,
                height_path,
                pak_path
            )
            
            if success:
                lib.logger.info(f"      📦 Bundled: {pak_filename}")
                processed_count += 1
                
                # Validate
                if not validator.validate_binary_header(pak_path, b'GSALPAK'):
                    lib.logger.error(f"      ❌ CORRUPT BUNDLE: {pak_path}")
                    os.remove(pak_path)
                    errors_count += 1
                
                # Upload
                if args.upload and s3_client:
                    remote_key = f"{tid}/bundles/composite/16/{pak_filename}"
                    # Use upload_task for sync or thread
                    uploader.upload_file_sync(s3_client, pak_path, remote_key)
            
            # H. Cleanup
            if not args.preserve_transient:
                shutil.rmtree(temp_tile_dir)
        except Exception as e:
            lib.logger.error(f"   ❌ Error processing tile {tx}_{ty}: {e}")
            errors_count += 1
            # Continue to next tile, don't crash entire job for one tile failure
            
    lib.logger.info(f"✨ Build Complete. Processed {processed_count} bundles. Skipped {skipped_count}. Errors {errors_count}.")
    
    if errors_count > 0:
        lib.logger.warning(f"⚠️  Completed with {errors_count} errors.")
        sys.exit(1) # Fail the job if any tile failed, so we know to check logs

def main():
    parser = argparse.ArgumentParser(description="Grid Salvo Asset Pipeline (Phase 5)")
    parser.add_argument("theatre_id", help="Theatre ID (e.g., krasnovia_gap)")
    
    # Build Scope
    parser.add_argument("--sector", default=None, 
                        help="Build Scope: 'center', 'full', or 'x_y'.")
    parser.add_argument("--mega-sector", default=None,
                        help="Distributed Build (Legacy): 'col_row' (e.g. 0_0).")
    parser.add_argument("--center-matrix", default=None,
                        help="Fast Iteration: '0-3' index. Splits center 4x4 into 4 quadrants.")
    
    # Modulo Sharding (New Production Mode)
    parser.add_argument("--shard-id", type=int, default=None,
                        help="Worker ID (0 to shard-count - 1)")
    parser.add_argument("--shard-count", type=int, default=None,
                        help="Total number of workers")
    
    # Flags
    parser.add_argument("--upload", action="store_true", help="Upload results to R2")
    parser.add_argument("--check-cloud", action="store_true", help="Check R2 for existing bundles before baking")
    parser.add_argument("--force", action="store_true", help="Rebuild existing bundles")
    parser.add_argument("--skip-math", action="store_true", help="Skip Gate 1 math validation")
    parser.add_argument("--preserve-transient", action="store_true", help="Keep temp files")
    parser.add_argument("--validate-existing", action="store_true", help="Check integrity")

    args = parser.parse_args()
    
    # Default fallback if no targeting arguments are provided
    has_shard = (args.shard_id is not None and args.shard_count is not None)
    if not args.sector and not args.mega_sector and args.center_matrix is None and not has_shard:
        args.sector = 'center'
    
    try:
        run_pipeline(args)
    except KeyboardInterrupt:
        lib.logger.info("🛑 Pipeline interrupted by user.")
        sys.exit(130)
    except Exception as e:
        lib.logger.critical(f"🛑 Unhandled Pipeline Exception: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()