"""
@file scripts/fetch_foundation.py
@stamp 2025-12-29T15:35:00+08:00
@architectural-role Orchestrator (Phase 2)
@description The Master Ingestion Script for 'Level 0' assets.
             Initializes the theatre directory, creates the PSOT manifest, and 
             coordinates the fetching of the three Global Assets (Visual, Physics, Logic).
@core-principles
  1. IDEMPOTENCY: Safely resumes if interrupted. Checks for existing files before fetching.
  2. MODULARITY: Delegates specific asset generation to 'foundation.visuals', 'foundation.physics', and 'foundation.logic'.
  3. A13 COMPLIANCE: Implements the 'Gate 1' Math Check before running if requested.
@api-declaration
  - init_theatre(id, name, lat, lon)
  - fetch_foundation(id, upload=False)
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem, r2_bucket]
    external_io: [https_apis, file_write]
"""

import os
import sys
import argparse
import json
import logging

# Ensure local libs are importable
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import theatre_lib as lib
import uploader
import config

# Lazy imports for sub-modules to prevent circular dependency issues during init
# (They will be imported inside fetch_foundation)

def init_theatre(tid, name, lat, lon, force=False):
    """
    Bootstraps the theatre directory and generates the Primary Source of Truth (PSOT) manifest.
    """
    base_path = os.path.join("public", "assets", "theatres", tid)
    
    # Safety Check
    if os.path.exists(base_path) and not force:
        lib.logger.warning(f"Theatre '{tid}' already exists at {base_path}")
        lib.logger.warning("Use --force to overwrite the manifest (safe for existing assets).")
        return

    os.makedirs(base_path, exist_ok=True)
    
    # PSOT Definition
    manifest = {
        "id": tid,
        "name": name,
        "origin": {
            "lat": float(lat), 
            "lon": float(lon)
        },
        "projection": {
            "type": "EPSG:3857_Custom",
            "maxAltitude": config.MAX_ENGINE_HEIGHT,
            "cosLat": 0.0 # Will be calculated by theatre_lib on load, but placeholder here
        },
        "files": {
            "visual_raw": "monolith_raw.png",      # Input for Stylize
            "height_bin": "heightmap_global.bin",  # L0 Physics (Raw Uint16)
            "logic": "data.png",                   # L0 Logic (OSM Raster)
        }
    }
    
    manifest_path = os.path.join(base_path, "manifest.json")
    with open(manifest_path, 'w') as f:
        json.dump(manifest, f, indent=2)
    
    lib.logger.info(f"✨ Theatre '{tid}' initialized.")
    lib.logger.info(f"   Origin: {lat}, {lon}")
    lib.logger.info(f"   Manifest: {manifest_path}")

def fetch_foundation(tid, upload=False, validate_math=True):
    """
    Orchestrates the acquisition of the three 'Level 0' Foundation Assets.
    """
    try:
        manifest = lib.load_manifest(tid)
    except Exception as e:
        lib.logger.error(f"Failed to load manifest: {e}")
        return

    # A13 Gate 1: Math Check
    if validate_math:
        # Import validator only when needed
        from baking import validator
        origin = manifest['origin']
        try:
            validator.validate_projection_math(origin['lat'], origin['lon'])
        except Exception as e:
            lib.logger.critical(f"🛑 GATE 1 FAILURE: {e}")
            sys.exit(1)

    lib.logger.info(f"🚀 Starting Foundation Fetch for '{manifest['name']}' ({tid})...")
    
    # Initialize Uploader
    s3 = None
    if upload:
        try:
            s3 = uploader.get_client()
            lib.logger.info("   ☁️  Uploader initialized.")
        except Exception as e:
            lib.logger.error(f"   ❌ Uploader init failed: {e}")
            return

    # Import Generators
    # Note: These scripts must exist in scripts/foundation/
    try:
        from foundation import visuals_core as visuals, physics, logic
    except ImportError as e:
        lib.logger.critical(f"❌ Could not import foundation modules: {e}")
        lib.logger.critical("   Ensure scripts/foundation/ contains visuals.py, physics.py, logic.py")
        sys.exit(1)

    # 1. Visual Monolith
    # ------------------
    if not os.path.exists(os.path.join(manifest['base_path'], "monolith_raw.png")):
        visuals.generate_visual_monolith(manifest)
    else:
        lib.logger.info("   ⏩ Visual Monolith exists. Skipping.")
    
    # Note: We don't upload monolith_raw.png. We upload the stylized result later.

    # 2. Physics Heightmap
    # --------------------
    h_path = os.path.join(manifest['base_path'], "heightmap_global.bin")
    if not os.path.exists(h_path):
        physics.generate_physics_map(manifest)
    else:
        lib.logger.info("   ⏩ Global Heightmap exists. Skipping.")
        
    if upload and os.path.exists(h_path):
        uploader.upload_file_sync(s3, h_path, f"{tid}/heightmap_global.bin")

    # 3. Logic Map
    # ------------
    l_path = os.path.join(manifest['base_path'], "data.png")
    if not os.path.exists(l_path):
        logic.generate_logic_map(manifest)
    else:
        lib.logger.info("   ⏩ Logic Map exists. Skipping.")

    if upload and os.path.exists(l_path):
        uploader.upload_file_sync(s3, l_path, f"{tid}/data.png")

    lib.logger.info(f"✨ Foundation Fetch Complete for {tid}.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch and build foundation assets")
    subparsers = parser.add_subparsers(dest='command', required=True)

    # Init Command
    init_parser = subparsers.add_parser('init', help='Initialize a new theatre')
    init_parser.add_argument('id', help='Theatre ID (folder name)')
    init_parser.add_argument('name', help='Display Name')
    init_parser.add_argument('lat', type=float, help='Center Latitude')
    init_parser.add_argument('lon', type=float, help='Center Longitude')
    init_parser.add_argument('--force', action='store_true', help='Overwrite existing manifest')

    # Fetch Command
    fetch_parser = subparsers.add_parser('fetch', help='Download assets from USGS/OSM')
    fetch_parser.add_argument('id', help='Theatre ID')
    fetch_parser.add_argument('--upload', action='store_true', help='Upload assets to R2 after generation')
    fetch_parser.add_argument('--skip-math', action='store_true', help='Skip Gate 1 math check')

    args = parser.parse_args()

    if args.command == "init":
        init_theatre(args.id, args.name, args.lat, args.lon, args.force)
    elif args.command == "fetch":
        # Invert skip flag for the function argument
        fetch_foundation(args.id, args.upload, validate_math=not args.skip_math)