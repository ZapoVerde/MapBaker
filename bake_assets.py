"""
@file scripts/bake_assets.py
@stamp 2025-12-25T17:30:00Z
@architectural-role Pipeline Orchestrator
@description The Master Builder. Coordinates the transformation of OSM vectors,
             satellite imagery, and physics data into the A5 Binary Asset Suite.
             Supports a 'Test Mode' for rapid validation of the pipeline stack.
"""

import os
import sys

# --- PATH CORRECTION ---
# Ensures 'theatre_lib' and 'baking' package are found regardless of CWD.
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.append(current_dir)

import argparse
import time
import shutil
import theatre_lib as lib

# Import Pipeline Modules
# Assumes 'scripts/baking/' is a package
from baking import fetcher, geometry, rubble, packer, stylize, textures

# --- CONFIGURATION ---
THEATRE_SIZE = 100000.0  # 100km
TILE_DIVISIONS = 16      # 16x16 Grid
TILE_SIZE = THEATRE_SIZE / TILE_DIVISIONS # 6250m

def get_tile_bounds(tx, tz):
    """
    Calculates the local metric bounds (min_x, min_z, max_x, max_z) for a tile.
    Origin (0,0) is Theatre Center.
    X+ is East, Z+ is South.
    """
    half = THEATRE_SIZE / 2.0
    
    min_x = (tx * TILE_SIZE) - half
    min_z = (tz * TILE_SIZE) - half
    max_x = min_x + TILE_SIZE
    max_z = min_z + TILE_SIZE
    
    return (min_x, min_z, max_x, max_z)

def run_test_suite(manifest, raw_buildings):
    """
    Executes the pipeline on a single representative tile (Center Grid).
    Generates artifacts into '_test_gen' for inspection.
    """
    print(f"\n🧪 STARTING TEST SUITE: {manifest['name']}")
    
    base_dir = manifest['base_path']
    test_dir = os.path.join(base_dir, "_test_gen")
    
    # 1. Prepare Workspace
    if os.path.exists(test_dir):
        shutil.rmtree(test_dir)
    os.makedirs(test_dir, exist_ok=True)
    
    print(f"   📂 Output Directory: {test_dir}")

    # 2. Select Center Tile (8, 8)
    tx, tz = TILE_DIVISIONS // 2, TILE_DIVISIONS // 2
    tile_id = f"{tx}_{tz}"
    bounds = get_tile_bounds(tx, tz)
    
    print(f"   🎯 Targeting Center Tile [{tile_id}] Bounds: {bounds}")

    # 3. Run Geometry Pipeline
    print(f"   ⚙️  Processing Geometry & Destruction...")
    v_buf, idx_meta = geometry.process_tile(raw_buildings, bounds)
    
    if v_buf:
        # 4. Run Rubble Pipeline
        r_buf = rubble.generate_rubble(idx_meta)
        
        # 5. Pack Binaries
        packer.write_buildings_bin(os.path.join(test_dir, "buildings.bin"), v_buf)
        packer.write_index_bin(os.path.join(test_dir, "building_index.bin"), idx_meta)
        packer.write_rubble_bin(os.path.join(test_dir, "rubble.bin"), r_buf)
        
        print(f"      ✅ Generated buildings.bin ({len(v_buf)} bytes)")
        print(f"      ✅ Generated rubble.bin ({len(r_buf)} bytes)")
        print(f"      ✅ Generated building_index.bin ({len(idx_meta)} entries)")
    else:
        print(f"      ⚠️  No buildings found in center tile. Try a different theatre or check coordinates.")

    # 6. Run Visual Pipeline (Stylize + KTX)
    print(f"   🎨 Testing Visual Pipeline...")
    raw_mono = os.path.join(base_dir, "monolith_raw.png")
    fallback_mono = os.path.join(base_dir, "monolith.jpg")
    
    src = raw_mono if os.path.exists(raw_mono) else fallback_mono
    
    if os.path.exists(src):
        # Stylize
        styled_path = os.path.join(test_dir, "monolith_styled.png")
        stylize.stylize_monolith(src, styled_path)
        
        # Compress
        ktx_path = os.path.join(test_dir, "monolith.ktx2")
        success = textures.encode_ktx2(styled_path, ktx_path)
        if success:
            print(f"      ✅ Generated monolith.ktx2")
    else:
        print(f"      ⚠️  No source monolith (raw/jpg) found. Skipping visuals.")

    print(f"\n✅ TEST COMPLETE. Inspection artifacts in: {test_dir}")

def run_production_build(manifest, raw_buildings):
    """
    Executes the full grid processing and asset generation.
    """
    print(f"\n🏭 STARTING PRODUCTION BUILD: {manifest['name']}")
    base_dir = manifest['base_path']
    
    # 1. Geometry & Rubble Loop
    print(f"   ⚙️  Processing Grid ({TILE_DIVISIONS}x{TILE_DIVISIONS})...")
    
    total_buildings = 0
    total_verts = 0
    
    for tz in range(TILE_DIVISIONS):
        sys.stdout.write(f"Row {tz+1:02d}: ")
        sys.stdout.flush()
        
        for tx in range(TILE_DIVISIONS):
            bounds = get_tile_bounds(tx, tz)
            tile_id = f"{tx}_{tz}"
            
            # A. Geometry
            v_buf, idx_meta = geometry.process_tile(raw_buildings, bounds)
            
            if not v_buf:
                sys.stdout.write(".")
                sys.stdout.flush()
                continue
                
            # B. Rubble
            r_buf = rubble.generate_rubble(idx_meta)
            
            # C. Write
            tile_dir = os.path.join(base_dir, "tiles", tile_id)
            packer.write_buildings_bin(os.path.join(tile_dir, "buildings.bin"), v_buf)
            packer.write_index_bin(os.path.join(tile_dir, "building_index.bin"), idx_meta)
            packer.write_rubble_bin(os.path.join(tile_dir, "rubble.bin"), r_buf)
            
            total_buildings += len(idx_meta)
            total_verts += len(v_buf) // 24
            sys.stdout.write("█")
            sys.stdout.flush()
            
        sys.stdout.write("\n")
        
    print(f"   ✅ Geometry Baked. {total_buildings:,} Buildings / {total_verts:,} Vertices.")

    # 2. Visual Pipeline
    print(f"   🎨 Processing Textures...")
    # Stylize (Raw -> PNG)
    stylize.process_theatre_visuals(base_dir)
    # Compress (PNG -> KTX2)
    textures.compress_monolith(base_dir)

def main():
    parser = argparse.ArgumentParser(description="Grid Salvo Asset Baker")
    parser.add_argument("theatre_id", help="Theatre ID (e.g., krasnovia_gap)")
    parser.add_argument("--test", action="store_true", help="Run a single-tile test suite for verification")
    
    args = parser.parse_args()
    
    try:
        manifest = lib.load_manifest(args.theatre_id)
    except Exception as e:
        print(f"❌ FATAL: {e}")
        return

    # Phase 1: Ingestion (Common to both modes)
    raw_buildings = fetcher.fetch_buildings(manifest)
    if not raw_buildings:
        return

    # Phase 2: Execution
    if args.test:
        run_test_suite(manifest, raw_buildings)
    else:
        run_production_build(manifest, raw_buildings)

if __name__ == "__main__":
    main()