"""
@file scripts/fetch_foundation.py
@stamp 2026-01-24T23:00:00Z
@architectural-role Orchestrator (Phase 2)
@description The Master Ingestion Script for 'Level 0' assets.
             Updated to include Global NLCD and Vector Caching in the seed payload.
             This moves the heavy OSM/NLCD operations to the single Seed job,
             preventing API throttling during the distributed Bake phase.
@core-principles
  1. MANIFEST AS SOURCE: The definition lives in data/manifests/manifest.json.
  2. EPHEMERAL HYDRATION: Can rebuild the 'public' runtime structure from scratch in CI.
  3. CLOUD FIRST: Workers download pre-baked Foundation (Images + Vectors) from R2.
@api-declaration
  - save_manifest(tid)
  - restore_manifest(tid)
  - init_theatre(id, name, lat, lon)
  - fetch_foundation(id, upload=False, allow_download=True)
  - download_foundation(tid) -> bool
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem, r2_bucket]
    external_io: [https_apis, file_write, file_read, aws_s3]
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

# Import Baking Fetcher for Vector Seeding
from baking import fetcher

try:
    import botocore
except ImportError:
    botocore = None

def get_source_manifest_path():
    """Locates the source manifest JSON path."""
    filename = "manifest.json"
    p1 = os.path.join("data", "manifests", filename)
    if os.path.exists(p1) or os.path.isdir(os.path.dirname(p1)): return p1
    p2 = os.path.join("scripts", "data", "manifests", filename)
    if os.path.exists(p2) or os.path.isdir(os.path.dirname(p2)): return p2
    return None

def save_manifest(tid):
    """Developer Utility: Runtime -> Source."""
    runtime_path = os.path.join("public", "assets", "theatres", tid, "manifest.json")
    if not os.path.exists(runtime_path):
        lib.logger.error(f"❌ Runtime manifest not found at {runtime_path}")
        return
    source_path = get_source_manifest_path()
    if not source_path: source_path = os.path.join("scripts", "data", "manifests", "manifest.json")
    try:
        os.makedirs(os.path.dirname(source_path), exist_ok=True)
        shutil.copy2(runtime_path, source_path)
        lib.logger.info(f"💾 Saved manifest from Runtime -> Source")
    except Exception as e:
        lib.logger.error(f"❌ Save failed: {e}")

def restore_manifest(tid):
    """CI Utility: Source -> Runtime."""
    source_path = get_source_manifest_path()
    if not source_path or not os.path.exists(source_path):
        lib.logger.error(f"❌ Source manifest not found in data/ or scripts/data/")
        raise FileNotFoundError(f"Source manifest missing")
    dest_dir = os.path.join("public", "assets", "theatres", tid)
    os.makedirs(dest_dir, exist_ok=True)
    dest_path = os.path.join(dest_dir, "manifest.json")
    shutil.copy2(source_path, dest_path)
    lib.logger.info(f"✅ Restored manifest to {dest_path}")

def init_theatre(tid, name, lat, lon, force=False):
    """Bootstraps a new theatre."""
    base_path = os.path.join("public", "assets", "theatres", tid)
    if os.path.isdir("scripts"): source_dir = os.path.join("scripts", "data", "manifests")
    else: source_dir = os.path.join("data", "manifests")
    
    if os.path.exists(base_path) and not force:
        lib.logger.warning(f"Theatre '{tid}' already exists")
        return

    os.makedirs(base_path, exist_ok=True)
    os.makedirs(source_dir, exist_ok=True)
    
    manifest = {
        "id": tid, "name": name,
        "origin": { "lat": float(lat), "lon": float(lon) },
        "projection": { "type": "EPSG:3857_Custom", "maxAltitude": config.MAX_ENGINE_HEIGHT, "cosLat": 0.0 },
        "files": { "visual_raw": "monolith_raw.png", "height_bin": "heightmap_global.bin", "logic": "data.png" }
    }
    
    with open(os.path.join(base_path, "manifest.json"), 'w') as f: json.dump(manifest, f, indent=2)
    with open(os.path.join(source_dir, "manifest.json"), 'w') as f: json.dump(manifest, f, indent=2)
    lib.logger.info(f"✨ Theatre '{tid}' initialized.")

def download_foundation(tid):
    """
    Attempts to download the extended Level 0 artifacts from R2.
    Includes Vectors and NLCD to offload processing from workers.
    """
    manifest = lib.load_manifest(tid)
    base_dir = manifest['base_path']
    s3 = uploader.get_client()
    
    # Extended Foundation File List
    files = {
        'heightmap_global.bin': f"{tid}/heightmap_global.bin",
        'data.png': f"{tid}/data.png",
        'monolith_raw.png': f"{tid}/monolith_raw.png",
        'landcover_global.png': f"{tid}/landcover_global.png", # The missing NLCD
        'vectors.json': f"{tid}/vectors.json"                  # The pre-fetched vectors
    }
    
    lib.logger.info(f"☁️  Attempting to download Foundation from R2...")
    
    success_count = 0
    for local_name, remote_key in files.items():
        local_path = os.path.join(base_dir, local_name)
        
        if os.path.exists(local_path):
            success_count += 1
            continue
            
        try:
            s3.download_file(config.R2_BUCKET_NAME, remote_key, local_path)
            lib.logger.info(f"   ⬇️  Downloaded {local_name}")
            success_count += 1
        except Exception:
            lib.logger.info(f"   ⚠️  Remote missing: {remote_key}")
            pass
            
    if success_count == len(files):
        lib.logger.info("   ✅ Foundation successfully restored from Cloud.")
        return True
    
    return False

def fetch_foundation(tid, upload=False, validate_math=True, allow_download=True):
    """
    Orchestrates the acquisition of the Foundation Assets.
    Now includes Vector caching and NLCD upload.
    """
    # Step 0: Ensure Manifest
    try:
        manifest = lib.load_manifest(tid)
    except FileNotFoundError:
        try:
            restore_manifest(tid)
            manifest = lib.load_manifest(tid)
        except Exception as e:
            lib.logger.error(f"FATAL: Manifest error: {e}")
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

    # OPTION A: CLOUD RESTORE
    if allow_download:
        if download_foundation(tid):
            return 

    # OPTION B: GENERATE FROM SOURCE
    lib.logger.info(f"🚀 Generating Foundation for '{manifest['name']}' (Source fetch)...")
    
    s3 = None
    if upload:
        try:
            s3 = uploader.get_client()
        except Exception as e:
            lib.logger.error(f"   ❌ Uploader init failed: {e}")

    try:
        from foundation import visuals_core as visuals, physics, logic
    except ImportError as e:
        lib.logger.critical(f"❌ Could not import foundation modules: {e}")
        sys.exit(1)

    # 1. Visual Monolith & NLCD
    # Note: generate_visual_monolith fetches NLCD internally if configured
    if not os.path.exists(os.path.join(manifest['base_path'], "monolith_raw.png")):
        visuals.generate_visual_monolith(manifest)
        if upload: 
            uploader.upload_file_sync(s3, os.path.join(manifest['base_path'], "monolith_raw.png"), f"{tid}/monolith_raw.png")
            # Also check for NLCD output and upload it
            nlcd_p = os.path.join(manifest['base_path'], "landcover_global.png")
            if os.path.exists(nlcd_p):
                uploader.upload_file_sync(s3, nlcd_p, f"{tid}/landcover_global.png")
    
    # 2. Physics Heightmap
    if not os.path.exists(os.path.join(manifest['base_path'], "heightmap_global.bin")):
        physics.generate_physics_map(manifest)
        if upload: 
            uploader.upload_file_sync(s3, os.path.join(manifest['base_path'], "heightmap_global.bin"), f"{tid}/heightmap_global.bin")

    # 3. Logic Map
    if not os.path.exists(os.path.join(manifest['base_path'], "data.png")):
        logic.generate_logic_map(manifest)
        if upload: 
            uploader.upload_file_sync(s3, os.path.join(manifest['base_path'], "data.png"), f"{tid}/data.png")

    # 4. Vector Cache (New Step)
    # Fetch vectors once, save to disk, and upload.
    vec_path = os.path.join(manifest['base_path'], "vectors.json")
    if not os.path.exists(vec_path):
        lib.logger.info("   💾 Caching Vectors for Distribution...")
        try:
            raw_vectors = fetcher.fetch_vectors(manifest)
            with open(vec_path, 'w') as f:
                json.dump(raw_vectors, f)
            if upload:
                uploader.upload_file_sync(s3, vec_path, f"{tid}/vectors.json")
        except Exception as e:
            lib.logger.error(f"   ❌ Vector fetch failed: {e}")

    lib.logger.info(f"✨ Foundation Complete.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch and build foundation assets")
    subparsers = parser.add_subparsers(dest='command', required=True)

    save_parser = subparsers.add_parser('save', help='Copy Runtime manifest back to Source')
    save_parser.add_argument('id', help='Theatre ID')

    restore_parser = subparsers.add_parser('restore', help='Copy manifest from source to runtime')
    restore_parser.add_argument('id', help='Theatre ID')

    init_parser = subparsers.add_parser('init', help='Initialize a new theatre')
    init_parser.add_argument('id', help='Theatre ID')
    init_parser.add_argument('name', help='Display Name')
    init_parser.add_argument('lat', type=float, help='Center Latitude')
    init_parser.add_argument('lon', type=float, help='Center Longitude')
    init_parser.add_argument('--force', action='store_true', help='Overwrite')

    fetch_parser = subparsers.add_parser('fetch', help='Download assets from USGS/OSM')
    fetch_parser.add_argument('id', help='Theatre ID')
    fetch_parser.add_argument('--upload', action='store_true', help='Upload assets to R2')
    fetch_parser.add_argument('--skip-math', action='store_true', help='Skip Gate 1 math check')
    fetch_parser.add_argument('--no-download', action='store_true', help='Force regeneration, ignore R2')

    args = parser.parse_args()

    try:
        if args.command == "save": save_manifest(args.id)
        elif args.command == "restore": restore_manifest(args.id)
        elif args.command == "init": init_theatre(args.id, args.name, args.lat, args.lon, args.force)
        elif args.command == "fetch": 
            fetch_foundation(
                args.id, 
                args.upload, 
                validate_math=not args.skip_math,
                allow_download=not args.no_download
            )
    except Exception as e:
        print(f"FAILED: {e}")
        sys.exit(1)