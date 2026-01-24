"""
@file scripts/fetch_foundation.py
@stamp 2026-01-24T21:30:00Z
@architectural-role Orchestrator (Phase 2)
@description The Master Ingestion Script for 'Level 0' assets.
             Updated to enforce 'manifest.json' as the singleton source filename.
@core-principles
  1. MANIFEST AS SOURCE: The definition lives in data/manifests/manifest.json.
  2. EPHEMERAL HYDRATION: Can rebuild the 'public' runtime structure from scratch in CI.
  3. PATH AGNOSTIC: Works whether CWD is the Repo Root (CI) or Project Root (Local).
@api-declaration
  - save_manifest(tid)
  - restore_manifest(tid)
  - init_theatre(id, name, lat, lon)
  - fetch_foundation(id, upload=False)
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem, r2_bucket]
    external_io: [https_apis, file_write, file_read]
"""

import os
import sys
import argparse
import json
import shutil
import logging

# Ensure local libs are importable
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import theatre_lib as lib
import uploader
import config

def get_source_manifest_path():
    """
    Locates the source manifest JSON path.
    We assume a Single-Theatre Repository structure where the source is always 'manifest.json'.
    """
    filename = "manifest.json"
    
    # Priority 1: CI Environment (Repo Root is 'scripts' content)
    # Path: ./data/manifests/manifest.json
    p1 = os.path.join("data", "manifests", filename)
    if os.path.exists(p1) or os.path.isdir(os.path.dirname(p1)):
        return p1
        
    # Priority 2: Local Environment (Repo is subfolder 'scripts')
    # Path: ./scripts/data/manifests/manifest.json
    p2 = os.path.join("scripts", "data", "manifests", filename)
    if os.path.exists(p2) or os.path.isdir(os.path.dirname(p2)):
        return p2
        
    return None

def save_manifest(tid):
    """
    Developer Utility: Copies the Runtime Manifest (public) BACK to Source Control (data).
    Run this after tweaking settings locally before committing.
    """
    # 1. Locate Runtime (Source for this operation)
    runtime_path = os.path.join("public", "assets", "theatres", tid, "manifest.json")
    
    if not os.path.exists(runtime_path):
        lib.logger.error(f"❌ Runtime manifest not found at {runtime_path}")
        return

    # 2. Locate Source (Destination for this operation)
    source_path = get_source_manifest_path()
    
    # If source doesn't exist yet (and get_source returned None), default to local structure
    if not source_path:
        source_path = os.path.join("scripts", "data", "manifests", "manifest.json")

    # 3. Copy
    try:
        os.makedirs(os.path.dirname(source_path), exist_ok=True)
        shutil.copy2(runtime_path, source_path)
        lib.logger.info(f"💾 Saved manifest from Runtime -> Source")
        lib.logger.info(f"   Src: {runtime_path}")
        lib.logger.info(f"   Dst: {source_path}")
        lib.logger.info("   👉 You can now commit changes.")
    except Exception as e:
        lib.logger.error(f"❌ Save failed: {e}")

def restore_manifest(tid):
    """
    Hydrates the runtime environment by copying the Source Manifest 
    from version control to the runtime 'public' folder.
    """
    # 1. Locate Source
    source_path = get_source_manifest_path()
    
    if not source_path or not os.path.exists(source_path):
        lib.logger.error(f"❌ Source manifest not found in data/ or scripts/data/")
        # In CI, we crash. In local, we might just be setting up.
        raise FileNotFoundError(f"Source manifest missing")
        
    # 2. Prepare Destination
    # Runtime expects: public/assets/theatres/{tid}/manifest.json
    dest_dir = os.path.join("public", "assets", "theatres", tid)
    os.makedirs(dest_dir, exist_ok=True)
    dest_path = os.path.join(dest_dir, "manifest.json")
    
    # 3. Copy
    shutil.copy2(source_path, dest_path)
    lib.logger.info(f"✅ Restored manifest to {dest_path}")

def init_theatre(tid, name, lat, lon, force=False):
    """
    Bootstraps the theatre directory and generates the Primary Source of Truth (PSOT) manifest.
    Also saves a copy to data/manifests/manifest.json.
    """
    base_path = os.path.join("public", "assets", "theatres", tid)
    
    # Determine Source Directory based on environment
    if os.path.isdir("scripts"):
        source_dir = os.path.join("scripts", "data", "manifests")
    else:
        source_dir = os.path.join("data", "manifests")
    
    if os.path.exists(base_path) and not force:
        lib.logger.warning(f"Theatre '{tid}' already exists at {base_path}")
        return

    os.makedirs(base_path, exist_ok=True)
    os.makedirs(source_dir, exist_ok=True)
    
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
            "cosLat": 0.0 
        },
        "files": {
            "visual_raw": "monolith_raw.png",      
            "height_bin": "heightmap_global.bin",  
            "logic": "data.png",                   
        }
    }
    
    # Write to Runtime
    manifest_path = os.path.join(base_path, "manifest.json")
    with open(manifest_path, 'w') as f:
        json.dump(manifest, f, indent=2)
        
    # Write to Source (Version Control) - Always 'manifest.json'
    source_path = os.path.join(source_dir, "manifest.json")
    with open(source_path, 'w') as f:
        json.dump(manifest, f, indent=2)
    
    lib.logger.info(f"✨ Theatre '{tid}' initialized.")
    lib.logger.info(f"   Runtime: {manifest_path}")
    lib.logger.info(f"   Source:  {source_path}")

def fetch_foundation(tid, upload=False, validate_math=True):
    """
    Orchestrates the acquisition of the three 'Level 0' Foundation Assets.
    """
    # Step 0: Ensure Manifest Exists (Auto-Restore)
    try:
        manifest = lib.load_manifest(tid)
    except FileNotFoundError:
        lib.logger.warning(f"Manifest missing in runtime. Attempting restore from source...")
        try:
            restore_manifest(tid)
            manifest = lib.load_manifest(tid)
        except Exception as e:
            lib.logger.error(f"FATAL: Could not load or restore manifest: {e}")
            sys.exit(1)

    # A13 Gate 1: Math Check
    if validate_math:
        from baking import validator
        origin = manifest['origin']
        try:
            validator.validate_projection_math(origin['lat'], origin['lon'])
        except Exception as e:
            lib.logger.critical(f"🛑 GATE 1 FAILURE: {e}")
            sys.exit(1)

    lib.logger.info(f"🚀 Starting Foundation Fetch for '{manifest['name']}' ({tid})...")
    
    s3 = None
    if upload:
        try:
            s3 = uploader.get_client()
            lib.logger.info("   ☁️  Uploader initialized.")
        except Exception as e:
            lib.logger.error(f"   ❌ Uploader init failed: {e}")
            # We continue even if upload fails, to generate local assets
            
    try:
        from foundation import visuals_core as visuals, physics, logic
    except ImportError as e:
        lib.logger.critical(f"❌ Could not import foundation modules: {e}")
        sys.exit(1)

    # 1. Visual Monolith
    if not os.path.exists(os.path.join(manifest['base_path'], "monolith_raw.png")):
        visuals.generate_visual_monolith(manifest)
    else:
        lib.logger.info("   ⏩ Visual Monolith exists. Skipping.")
    
    # 2. Physics Heightmap
    h_path = os.path.join(manifest['base_path'], "heightmap_global.bin")
    if not os.path.exists(h_path):
        physics.generate_physics_map(manifest)
    else:
        lib.logger.info("   ⏩ Global Heightmap exists. Skipping.")
        
    if upload and os.path.exists(h_path) and s3:
        uploader.upload_file_sync(s3, h_path, f"{tid}/heightmap_global.bin")

    # 3. Logic Map
    l_path = os.path.join(manifest['base_path'], "data.png")
    if not os.path.exists(l_path):
        logic.generate_logic_map(manifest)
    else:
        lib.logger.info("   ⏩ Logic Map exists. Skipping.")

    if upload and os.path.exists(l_path) and s3:
        uploader.upload_file_sync(s3, l_path, f"{tid}/data.png")

    lib.logger.info(f"✨ Foundation Fetch Complete for {tid}.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch and build foundation assets")
    subparsers = parser.add_subparsers(dest='command', required=True)

    # Save Command (Runtime -> Source)
    save_parser = subparsers.add_parser('save', help='Copy Runtime manifest back to Source')
    save_parser.add_argument('id', help='Theatre ID')

    # Restore Command (Source -> Runtime)
    restore_parser = subparsers.add_parser('restore', help='Copy manifest from source to runtime')
    restore_parser.add_argument('id', help='Theatre ID')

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

    try:
        if args.command == "save":
            save_manifest(args.id)
        elif args.command == "restore":
            restore_manifest(args.id)
        elif args.command == "init":
            init_theatre(args.id, args.name, args.lat, args.lon, args.force)
        elif args.command == "fetch":
            fetch_foundation(args.id, args.upload, validate_math=not args.skip_math)
    except Exception as e:
        print(f"FAILED: {e}")
        sys.exit(1)