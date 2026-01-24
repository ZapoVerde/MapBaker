/**
 * @file scripts/rebuild_commands.md
 * @stamp 2026-01-24T17:15:00Z
 * @architectural-role Documentation (Build Ops)
 * @description Authoritative guide for the Grid Salvo Asset Pipeline (v4.3).
 *              Covers the "Iron Core" architecture, Foundation fetching, Asset Baking, and Debugging.
 *              Updated to include Production Modulo Sharding commands.
 * @contract
 *   assertions:
 *     purity: pure
 *     state_ownership: none
 *     external_io: none
 */

# THEATRE BUILD PIPELINE COMMANDS (v4.3)

This document defines the operational commands for generating and maintaining Grid Salvo theatres. The pipeline utilizes a **"Phase 0" Gatekeeper** architecture, ensuring mathematical precision before heavy processing begins.

---

### 0. ENVIRONMENT SETUP
Ensure your `.env` file contains the R2 credentials if you intend to upload.
```bash
R2_ACCOUNT_ID=your_account_id
R2_ACCESS_KEY_ID=your_access_key
R2_SECRET_ACCESS_KEY=your_secret_key
```

**Prerequisites:**
```bash
# Install dependencies
pip install -r requirements.txt
```

---

### 1. PHASE 2: THE FOUNDATION (Level 0 Assets)
Before baking tiles, you must initialize the theatre and fetch the global assets (Monolith, Heightmap, Logic Map).

**Command:** `scripts/fetch_foundation.py`

#### Initialize a New Theatre
Creates the folder structure and `manifest.json`.
```bash
python scripts/fetch_foundation.py init krasnovia_gap "The Skagit Gap" 48.50 -122.22
```

#### Fetch Global Assets
Downloads 4K Visuals, 32-bit Physics TIFFs (converted to Uint16), and rasterizes OSM vectors for the Logic Map.
*   `--upload`: Pushes the 3 generated files to R2 immediately.
*   `--skip-math`: Bypasses the Gate 1 Projection integrity check (Not recommended).
```bash
python scripts/fetch_foundation.py fetch krasnovia_gap --upload
```

---

### 2. PHASE 5: ASSET BAKING (Level 1 Assets)
The main loop. Processes vector data, performs transient terrain analysis, and generates binary bundles.

**Command:** `scripts/bake_assets.py`

#### Option A: The "Golden Square" (Fast Iteration)
Bakes only the central ~5km x 5km sector (Center ±2 grid tiles). Ideal for testing code changes locally.
```bash
python scripts/bake_assets.py krasnovia_gap --sector center
```

#### Option B: Distributed Production Build (Modulo Sharding)
To bake the full 100km theatre using multiple workers (e.g., CI Runners).
The map is split into `N` logical shards. Each worker processes `1/N` of the tiles, distributed evenly across the map to balance load.

**Worker 1 of 20:**
```bash
python scripts/bake_assets.py krasnovia_gap --shard-id 0 --shard-count 20 --upload --check-cloud
```

**Worker 20 of 20:**
```bash
python scripts/bake_assets.py krasnovia_gap --shard-id 19 --shard-count 20 --upload --check-cloud
```

**Flags:**
*   `--force`: Overwrites existing `.pak` bundles. (Default: Skips existing).
*   `--upload`: Uploads bundles to R2 after generation.
*   `--check-cloud`: Queries R2 before starting to skip tiles that are already uploaded (Stateless Resume).
*   `--preserve-transient`: Keeps the intermediate `temp/{tile_id}/` folder for inspection.

---

### 3. QUALITY ASSURANCE (Auditing)
Verifies that the generated binary assets comply with the **Spec A2 Universal Header**.

**Command:** `scripts/verify_assets.py`

```bash
python scripts/verify_assets.py krasnovia_gap
```
*   Scans Global Assets (`heightmap_global.bin`).
*   Samples 5 random bundles from the output directory to check header alignment.

---

### 4. DEEP DIVE INSPECTION
To look inside the opaque binary bundles (`.pak`) or heightmaps (`.bin`).

**Command:** `scripts/debug/inspect_asset.py`

#### List Contents (Table of Contents)
Prints the files contained within a bundle, their offsets, and sizes.
```bash
python scripts/debug/inspect_asset.py public/assets/theatres/krasnovia_gap/bundles/composite/16/42_42.pak
```

#### Extract Contents
Dumps the internal files (e.g., `buildings.bin`, `rubble.bin`) to a folder named `_dump` for manual inspection.
```bash
python scripts/debug/inspect_asset.py public/assets/theatres/krasnovia_gap/bundles/composite/16/42_42.pak --extract
```

---

### 5. TROUBLESHOOTING

**"Math Failure: Origin projected to..."**
*   **Cause:** The `shapely` or `math` libraries are producing results inconsistent with the TypeScript runtime expectations.
*   **Fix:** Run `pytest scripts/tests/test_projection.py` to diagnose the drift.

**"Logic Map failed during OSM query"**
*   **Cause:** Overpass API timeout or rate limit.
*   **Fix:** The pipeline auto-retries using `network.py`. Wait 5 minutes and try again.

**"Corrupt Bundle"**
*   **Cause:** The script crashed mid-write.
*   **Fix:** Run with `--validate-existing` to detect and auto-delete corrupt files, or use `--force` to rebuild.