/**
 * @file scripts/rebuild_commands.md
 * @stamp 2025-12-22T07:30:00Z
 * @architectural-role Documentation (Build Ops)
 * @description authoritative guide for the theatre asset pipeline. Optimized for GUI-centric workflows.
 * @contract
 *   assertions:
 *     purity: pure
 *     state_ownership: none
 *     external_io: none
 */

# THEATRE BUILD PIPELINE COMMANDS

This document defines the operational commands for generating and maintaining Grid Salvo theatres. The pipeline utilizes a high-performance **"Double Pipeline"** architecture:
1.  **Multiprocessing (CPU):** Bypasses the Python GIL to use all CPU cores for image compositing.
2.  **Multithreading (I/O):** Uses a background thread pool for high-concurrency R2/S3 uploads.

---

### 0. ENVIRONMENT SETUP
Ensure your `.env` file contains the R2 credentials. These must also be added to **GitHub Repository Secrets** for the GUI workflow to function.
```bash
R2_ACCOUNT_ID=your_account_id
R2_ACCESS_KEY_ID=your_access_key
R2_SECRET_ACCESS_KEY=your_secret_key
VITE_R2_URL=https://pub-xxxx.r2.dev
```

---

### 1. THE GITHUB GUI WORKFLOW (Remote Control)
For daily work (changing colors, adding roads, tweaking styles), you do not need to use the terminal. You can trigger the Cloud Baker using **Commit Message Tags**.

| Tag | logic | Use Case |
| :--- | :--- | :--- |
| **No Tag** | `update files` | Normal save. Does NOT trigger a bake. Saves compute minutes. |
| **`[bake]`** | **Smart Sync** | Checks R2 inventory. Only bakes tiles that are missing. |
| **`[bake force]`** | **Full Rebuild** | Deletes/Overwrites everything. Use this if you changed colors or styles. |

**How to use with the VS Code / GitHub GUI:**
1.  Edit your `config.py` (e.g., change `PALETTE['WATER']`).
2.  Open the **Source Control** panel in the GUI.
3.  Type your message: `Deepened the blue of the ocean [bake force]`
4.  Click **Commit** then **Push**.
5.  GitHub handles the rest. Watch progress in the **Actions** tab on GitHub.com.

---

### 2. INITIAL BOOTSTRAP (Local Terminal)
Use these when starting a brand new theatre. These fetch the "Raw Materials."
```bash
# 1. Create directory structure & manifest
python scripts/fetch_map.py init krasnovia_gap "The Skagit Gap" 48.50 -122.22

# 2. Download 4K Satellite imagery & Heightmaps
python scripts/fetch_map.py fetch krasnovia_gap --upload

# 3. Download OSM Road/Water vectors
python scripts/fetch_vectors.py krasnovia_gap
```

---

### 3. THE BAKE COMMAND (Detailed Reference)
The script `scripts/bake_tiles.py` is the engine. Here are the full command details:

#### Standard Local Bake
Bakes all tiles to your local `tiles/topo/` folder. Does not upload.
```bash
python scripts/bake_tiles.py krasnovia_gap
```

#### Smart-Sync Upload (Cloud Aware)
The `--check-cloud` flag is the most important for "noobs." It allows you to run the baker on a fresh machine (or GitHub Runner) without downloading the existing tiles first. It asks R2: "What do you already have?" and only builds the gaps.
```bash
python scripts/bake_tiles.py krasnovia_gap --upload --check-cloud
```

#### The "Surgical" Force Rebuild
Forces a re-render of every tile and uploads them. It uses **Streaming Mode**: tiles are deleted locally immediately after upload to save disk space.
```bash
python scripts/bake_tiles.py krasnovia_gap --upload --force
```

#### The "Dual-Sync" Archive
Forces a rebuild and upload, but **keeps** the local files. Use this if you want a local backup of the thousands of generated PNGs.
```bash
python scripts/bake_tiles.py krasnovia_gap --upload --force --keep-local
```

---

### 4. ARGUMENT DEFINITIONS
- `--max-zoom [N]`: Limits depth. Default is 17. Use a lower number (13-14) for fast testing.
- `--force`: Ignore existing files. Rebuild everything.
- `--upload`: Enable R2 background uploader.
- `--check-cloud`: Query R2 for existing files before starting (prevents redundant work).
- `--keep-local`: Prevents the script from deleting local tiles after successful upload.

---

### ARCHITECTURAL NOTES
- **Precision:** Height data is exported to `heightmap.bin` in 16-bit Little Endian format for sub-meter vertical fidelity in the game engine.
- **Double Pipeline:** 
    - `BAKE_WORKERS` (Default: CPU Cores - 1) handle the heavy Image processing.
    - `UPLOAD_THREADS` (Default: 20) handle the network latency of pushing to R2.
- **Cost Awareness:** Running with `[bake]` (Smart Sync) is significantly cheaper/faster than `[bake force]`. Use force only when visual styles change.
