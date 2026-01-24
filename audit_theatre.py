"""
@file audit_theatre.py
@stamp 2026-01-24T23:55:00Z
@architectural-role Quality Assurance (Auditor)
@description Performs a Sparse-Aware completeness audit of a built theatre.
             Calculates which tiles SHOULD exist based on vector data and 
             cross-references them against Local or R2 storage.
@core-principles
  1. SPARSE AWARENESS: Does not expect tiles for empty wilderness.
  2. INTEGRITY GATING: Validates binary headers to detect truncated uploads.
  3. CI COMPLIANCE: Exits with non-zero code if gaps or corruptions are found.
@api-declaration
  - main()
@contract
  assertions:
    purity: stateful
    state_ownership: [filesystem, r2_bucket]
    external_io: [file_read, aws_s3, stdout]
"""

import os
import sys
import json
import argparse
import logging

# Ensure local libs are importable
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import theatre_lib as lib
import binary_utils
import uploader
import config
from baking import spatial, validator

def run_audit(args):
    tid = args.theatre_id
    
    # 1. Load Manifest & Seed Vectors
    try:
        manifest = lib.load_manifest(tid)
        vec_path = os.path.join(manifest['base_path'], "vectors.json")
        if not os.path.exists(vec_path):
            lib.logger.critical(f"🛑 Audit Failed: Missing {vec_path}. Run seed job first.")
            sys.exit(1)
            
        with open(vec_path, 'r') as f:
            raw_vectors = json.load(f)
    except Exception as e:
        lib.logger.critical(f"🛑 Initialization Error: {e}")
        sys.exit(1)

    lib.logger.info(f"🔍 Auditing Theatre: {manifest['name']} ({tid})")

    # 2. Determine Required Tiles (Intent)
    # Replicate the exact logic used in bake_assets.py
    grid_size = lib.Z16_GRID_DIVISIONS
    theatre_size = lib.THEATRE_SIZE_M
    grid_index = spatial.index_vectors(raw_vectors, grid_size, theatre_size)
    
    required_tiles = set()
    for (tx, ty), content in grid_index.items():
        has_content = (
            len(content.get('buildings', [])) > 0 or 
            len(content.get('roads', [])) > 0 or
            len(content.get('vegetation', [])) > 0
        )
        if has_content:
            required_tiles.add(f"{tx}_{ty}")

    lib.logger.info(f"   🎯 Intent: {len(required_tiles)} tiles required based on vector density.")

    # 3. Fetch Existing Inventory
    found_tiles = {} # mapping id -> size
    
    if args.cloud:
        lib.logger.info("   ☁️  Scanning Cloud Inventory (R2)...")
        s3 = uploader.get_client()
        prefix = f"{tid}/bundles/composite/16/"
        paginator = s3.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=config.R2_BUCKET_NAME, Prefix=prefix):
            if 'Contents' in page:
                for obj in page['Contents']:
                    key = obj['Key']
                    if key.endswith(".pak"):
                        tile_id = os.path.basename(key).replace(".pak", "")
                        found_tiles[tile_id] = obj['Size']
    else:
        lib.logger.info("   📂 Scanning Local Inventory...")
        bundle_dir = os.path.join(manifest['base_path'], "bundles", "composite", "16")
        if os.path.exists(bundle_dir):
            for f in os.listdir(bundle_dir):
                if f.endswith(".pak"):
                    tile_id = f.replace(".pak", "")
                    found_tiles[tile_id] = os.path.getsize(os.path.join(bundle_dir, f))

    # 4. Analyze Gaps
    missing = required_tiles - set(found_tiles.keys())
    extras = set(found_tiles.keys()) - required_tiles
    
    # 5. Header Integrity Check (Sampling or Exhaustive)
    corrupt = []
    if args.validate and not args.cloud:
        lib.logger.info(f"   🛡️  Validating headers for {len(found_tiles)} local packs...")
        for tile_id in found_tiles:
            path = os.path.join(manifest['base_path'], "bundles", "composite", "16", f"{tile_id}.pak")
            if not validator.validate_binary_header(path, b'GSALPAK'):
                corrupt.append(tile_id)

    # 6. Final Report
    lib.logger.info("-" * 40)
    lib.logger.info(f"✅ Found:     {len(found_tiles)}")
    if missing:
        lib.logger.error(f"❌ Missing:   {len(missing)} (GAPS DETECTED)")
        for m in sorted(list(missing))[:10]:
            lib.logger.error(f"      - {m}.pak")
        if len(missing) > 10: lib.logger.error(f"      ... and {len(missing)-10} more.")
    else:
        lib.logger.info("   Completeness: 100%")

    if extras:
        lib.logger.warning(f"⚠️  Extras:    {len(extras)} (Unexpected tiles found)")
        
    if corrupt:
        lib.logger.error(f"❌ Corrupt:   {len(corrupt)} (Invalid headers)")

    lib.logger.info("-" * 40)

    # Exit Strategy
    if missing or corrupt:
        lib.logger.critical("🛑 Audit FAILED.")
        sys.exit(1)
    else:
        lib.logger.info("✨ Audit PASSED.")
        sys.exit(0)

def main():
    parser = argparse.ArgumentParser(description="Grid Salvo Theatre Auditor")
    parser.add_argument("theatre_id", help="Theatre ID")
    parser.add_argument("--cloud", action="store_true", help="Audit R2 storage instead of local")
    parser.add_argument("--validate", action="store_true", help="Perform header validation (Local only)")
    
    args = parser.parse_args()
    run_audit(args)

if __name__ == "__main__":
    main()