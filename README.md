# Grid Salvo Asset Baker (Open Source Bakery)

The authoritative asset generation pipeline for **Grid Salvo**, a mobile-first artillery mercenary simulation. This Python suite transforms raw geospatial data (USGS Lidar, OSM Vectors, NLCD Land Cover) into optimized, hybrid-resolution binary assets for the runtime engine.

**Architecture:** Phase 5 (Spec A5, A10, A13)
**License:** MIT

---

## 🏗️ Architecture Overview

The pipeline implements the **"Sim-Cade" Hybrid Architecture**:
1.  **Transient Analysis (Z18):** Fetches high-res (0.6m) data to detect tactical features (ditches, berms) and generate "Ghost" vegetation.
2.  **Composite Bundling (Z16):** Packs Visuals (WebP), Physics (Uint16), and Vectors (Binary) into a single downloadable `.pak` file per 1.2km sector.
3.  **Strict Parity:** Enforces 1cm coordinate precision between Python (Build) and TypeScript (Runtime) via `theatre_lib.py`.

---

## 🚀 Getting Started

### Prerequisites
*   Python 3.10+
*   `pip`
*   **System Libraries:** `libgl1` (required for OpenCV)

### Installation
Run all commands from the **Repository Root**.

```bash
# 1. Install Dependencies
pip install -r scripts/requirements.txt
```

### Environment Setup
If you intend to upload generated assets to Cloudflare R2, create a `.env` file in the root (do not commit this):

```ini
R2_ACCOUNT_ID=your_id
R2_ACCESS_KEY_ID=your_key
R2_SECRET_ACCESS_KEY=your_secret
```

---

## 🛠️ Usage Commands

### 1. Initialize a Theatre
Sets up the directory structure and Primary Source of Truth (Manifest) in `public/assets/theatres/`.

```bash
# Syntax: init <id> <name> <lat> <lon>
python scripts/fetch_foundation.py init krasnovia_gap "The Skagit Gap" 48.50 -122.22
```

### 2. Fetch Foundation (Level 0)
Downloads the 4K Monolith, Global Heightmap, and Logic Data.
*   **Note:** This step includes the **Gate 1 Math Validation**.

```bash
python scripts/fetch_foundation.py fetch krasnovia_gap
```

### 3. Bake Assets (Level 1)
Runs the main pipeline.
*   `--sector center`: Bakes only the central 5x5km area (Fast, for dev).
*   `--sector full`: Bakes the entire 100km theatre (Slow, for CI).

```bash
python scripts/bake_assets.py krasnovia_gap --sector center
```

### 4. Quality Assurance
Audits the generated binary headers against Spec A2.

```bash
python scripts/verify_assets.py krasnovia_gap
```

---

## 📂 Directory Structure

*   `scripts/`: Python source code for the pipeline.
*   `public/assets/theatres/`: Output directory for generated assets.
*   `docs/`: Architectural specifications (A0-A13).

## 🤝 Contributing

This project enforces **Validation Gates**:
1.  **Gate 1 (Math):** Projection logic is tested before any IO occurs.
2.  **Gate 2 (Binary):** Every generated `.pak` file is read back immediately to verify header integrity.

See `docs/specifications/A13-Pipeline_Quality.md` for details.