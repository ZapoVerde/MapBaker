"""
@file scripts/baking/stylize.py
@stamp 2025-12-25T14:00:00Z
@architectural-role Image Processor (NPR)
@description Applies Non-Photorealistic Rendering (NPR) filters to raw satellite imagery.
             Transforms noisy photos into "Sim-Cade" game textures.
@core-principles
1. SIGNAL-TO-NOISE: Reduces high-frequency texture noise (waves, trees) so units stand out.
2. PALETTE REDUCTION: Quantizes colors to create a 'painted' look.
3. EDGE PRESERVATION: Uses Bilateral filtering to keep roads and coastlines sharp.
"""

import cv2
import numpy as np
import os

def stylize_monolith(input_path, output_path):
    """
    Reads a raw image, applies the 'Cartoon' filter chain, and saves the result.
    
    Args:
        input_path (str): Path to raw RGB image (e.g. monolith_raw.png).
        output_path (str): Path to save styled image (e.g. monolith.png).
    """
    if not os.path.exists(input_path):
        print(f"⚠️  Stylize skipped: {input_path} not found.")
        return

    print(f"   🎨 Applying NPR Stylization to {os.path.basename(input_path)}...")

    # 1. Read (OpenCV loads as BGR)
    img = cv2.imread(input_path)
    
    # 2. Downscale for processing (Optional performance tweak, but we keep 4K for detail)
    # We work on the full resolution to maintain road visibility.

    # 3. Bilateral Filter (The "Smoothing" Step)
    # d=9: Diameter of pixel neighborhood
    # sigmaColor=75: Mix colors that are somewhat different
    # sigmaSpace=75: Mix pixels that are somewhat far
    # Effect: "Plastic" look, removes grain but keeps hard edges.
    smooth = cv2.bilateralFilter(img, d=9, sigmaColor=75, sigmaSpace=75)

    # 4. Color Quantization (The "Posterization" Step)
    # Reduces the number of colors. We use simple integer division.
    # e.g., 64 levels per channel.
    # Logic: (val // bucket) * bucket
    # Adds a subtle "banded" look.
    bucket = 24
    quantized = (smooth // bucket) * bucket + (bucket // 2)
    
    # 5. Desaturation (The "Readability" Step)
    # Convert to HSV, lower Saturation (S), convert back.
    hsv = cv2.cvtColor(quantized.astype(np.uint8), cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    
    # Reduce saturation by 20%
    s = s.astype(np.float32) * 0.8
    s = np.clip(s, 0, 255).astype(np.uint8)
    
    final_hsv = cv2.merge([h, s, v])
    final_bgr = cv2.cvtColor(final_hsv, cv2.COLOR_HSV2BGR)

    # 6. Save
    # Ensure standard PNG compression
    cv2.imwrite(output_path, final_bgr, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    
    print(f"   ✅ Stylized image saved: {output_path}")

# --- Helper for Pipeline Integration ---
def process_theatre_visuals(base_dir):
    """
    Pipeline hook to process the raw visual assets.
    """
    raw_path = os.path.join(base_dir, "monolith_raw.png")
    final_path = os.path.join(base_dir, "monolith.png")
    
    if os.path.exists(raw_path):
        stylize_monolith(raw_path, final_path)
    else:
        # Fallback if fetch_map didn't produce a _raw file
        fallback = os.path.join(base_dir, "monolith.jpg")
        if os.path.exists(fallback):
             stylize_monolith(fallback, final_path)