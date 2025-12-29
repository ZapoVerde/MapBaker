"""
@file scripts/baking/textures.py
@stamp 2025-12-25T12:00:00Z
@architectural-role Texture Processor
@description Wrapper for KTX2 / Basis Universal texture compression.
             Handles the conversion of raw PNG/JPG monoliths into GPU-native
             KTX2 assets (UASTC) for VRAM efficiency.
@core-principles
1. BINARY SUPREMACY: Prefer GPU-native formats (KTX2) over delivery formats (JPG).
2. PRE-BAKED MIPMAPS: Generate mipmaps at build time to save runtime processing.
3. FAIL-SOFT: If KTX tools are missing, warn but allow the pipeline to continue (or fail if strict).
"""

import os
import subprocess
import shutil
import sys

# --- CONFIGURATION ---
# UASTC is higher quality/larger size than ETC1S.
# For a "Monolith" (Map Ground), we want detail, so UASTC is preferred.
# Level 3 is a good balance of compression speed vs quality.
COMPRESSION_ARGS = [
    "--t2",          # KTX2 format
    "--uastc", "3",  # UASTC compression level 3
    "--genmipmap",   # Pre-calculate mipmaps
    "--srgb",        # Assume sRGB input (color data)
]

def check_dependencies():
    """Checks if 'toktx' is available in the system PATH."""
    return shutil.which("toktx") is not None

def encode_ktx2(input_path, output_path):
    """
    Converts an image to KTX2 using the CLI tool 'toktx'.
    
    Args:
        input_path (str): Path to source image (PNG/JPG).
        output_path (str): Path to destination .ktx2 file.
    
    Returns:
        bool: True if successful, False otherwise.
    """
    if not check_dependencies():
        print("❌ 'toktx' not found. Cannot generate KTX2.")
        print("   Install KTX-Software: https://github.com/KhronosGroup/KTX-Software")
        return False
        
    # Ensure output directory exists
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    cmd = ["toktx"] + COMPRESSION_ARGS + [output_path, input_path]
    
    try:
        # Run subprocess, suppress output unless error
        result = subprocess.run(
            cmd, 
            stdout=subprocess.PIPE, 
            stderr=subprocess.PIPE,
            text=True
        )
        
        if result.returncode != 0:
            print(f"❌ KTX2 Encoding Failed for {input_path}")
            print(result.stderr)
            return False
            
        return True
        
    except Exception as e:
        print(f"❌ KTX2 Subprocess Error: {e}")
        return False

def compress_monolith(base_dir):
    """
    Orchestrator helper to convert the standard monolith.
    
    Args:
        base_dir (str): Theatre directory path.
    """
    # Prefer PNG source for quality, fall back to JPG
    src_png = os.path.join(base_dir, "monolith.png")
    src_jpg = os.path.join(base_dir, "monolith.jpg")
    dest_ktx = os.path.join(base_dir, "monolith.ktx2")
    
    source = None
    if os.path.exists(src_png):
        source = src_png
    elif os.path.exists(src_jpg):
        source = src_jpg
        
    if not source:
        print("⚠️  No source monolith found (png/jpg) to compress.")
        return
        
    print(f"   🎨 Compressing Monolith to KTX2 (UASTC)...")
    if encode_ktx2(source, dest_ktx):
        # Calculate savings logic or simple reporting
        src_size = os.path.getsize(source) / (1024*1024)
        dst_size = os.path.getsize(dest_ktx) / (1024*1024)
        print(f"   ✅ KTX2 Generated: {dst_size:.2f}MB (Source: {src_size:.2f}MB)")
        print(f"      GPU VRAM Estimate: ~16MB (vs ~64MB uncompressed)")