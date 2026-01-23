"""
@file scripts/debug_vectors.py
@stamp 2025-12-30T14:20:00+08:00
@architectural-role Utility (Debug)
@description Analyzes the spatial distribution of ingested vector data.
             Generates an SVG scatter plot of building centroids relative to the
             Theatre Origin to verify coordinate projection and density.
@core-principles
  1. READ-ONLY: Does not modify assets or manifest.
  2. VISUAL FEEDBACK: Produces 'vector_debug.svg' for quick human assessment.
  3. STATISTICS: Prints bounds and counts to console.
@contract
  assertions:
    purity: read-only
    state_ownership: none
    external_io: [file_read, file_write, stdout]
"""

import sys
import os
import json
import statistics

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import theatre_lib as lib
from baking import fetcher

def generate_svg(buildings, output_path, size_m=10000.0):
    """
    Generates a simple SVG plot of building locations.
    Focuses on the central area (size_m x size_m).
    """
    canvas_size = 1024
    scale = canvas_size / size_m
    half_size = size_m / 2.0
    
    header = f'<svg viewBox="0 0 {canvas_size} {canvas_size}" xmlns="http://www.w3.org/2000/svg" style="background:#111">'
    footer = '</svg>'
    
    # Draw Grid (1km lines)
    grid_lines = []
    km_step = 1000
    for i in range(int(-half_size), int(half_size), km_step):
        # Map world X to screen X
        scr_x = (i + half_size) * scale
        scr_y = (i + half_size) * scale
        
        # Vertical line
        grid_lines.append(f'<line x1="{scr_x}" y1="0" x2="{scr_x}" y2="{canvas_size}" stroke="#333" stroke-width="1" />')
        # Horizontal line
        grid_lines.append(f'<line x1="0" y1="{scr_y}" x2="{canvas_size}" y2="{scr_y}" stroke="#333" stroke-width="1" />')
        
    # Draw Origin Crosshair
    mid = canvas_size / 2
    grid_lines.append(f'<line x1="{mid}" y1="0" x2="{mid}" y2="{canvas_size}" stroke="#0F0" stroke-width="2" />')
    grid_lines.append(f'<line x1="0" y1="{mid}" x2="{canvas_size}" y2="{mid}" stroke="#0F0" stroke-width="2" />')

    # Draw Buildings
    dots = []
    visible_count = 0
    
    for b in buildings:
        # Calculate Centroid
        xs = [p[0] for p in b['pts']]
        zs = [p[1] for p in b['pts']]
        cx = sum(xs) / len(xs)
        cz = sum(zs) / len(zs)
        
        # Filter to view window
        if abs(cx) > half_size or abs(cz) > half_size:
            continue
            
        visible_count += 1
        
        # Project to SVG
        sx = (cx + half_size) * scale
        sy = (cz + half_size) * scale
        
        dots.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="2" fill="#F00" opacity="0.6" />')

    with open(output_path, 'w') as f:
        f.write(header + '\n')
        f.write('\n'.join(grid_lines) + '\n')
        f.write('\n'.join(dots) + '\n')
        f.write(footer)
        
    return visible_count

def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/debug_vectors.py <theatre_id>")
        return

    tid = sys.argv[1]
    
    try:
        manifest = lib.load_manifest(tid)
    except Exception as e:
        print(f"❌ Error: {e}")
        return

    print(f"🔍 Analyzing Vector Data for '{tid}'...")
    print(f"   Origin: {manifest['origin']['lat']}, {manifest['origin']['lon']}")
    
    # 1. Fetch
    buildings = fetcher.fetch_buildings(manifest)
    
    if not buildings:
        print("   ❌ No buildings found.")
        return

    # 2. Analyze Stats
    xs = []
    zs = []
    for b in buildings:
        for p in b['pts']:
            xs.append(p[0])
            zs.append(p[1])
            
    min_x, max_x = min(xs), max(xs)
    min_z, max_z = min(zs), max(zs)
    
    print(f"\n📊 Statistics:")
    print(f"   Total Buildings: {len(buildings)}")
    print(f"   Bounds X: {min_x:.1f} to {max_x:.1f} (Width: {max_x - min_x:.1f}m)")
    print(f"   Bounds Z: {min_z:.1f} to {max_z:.1f} (Height: {max_z - min_z:.1f}m)")
    
    # 3. Generate SVG
    svg_path = "vector_debug.svg"
    # View window: 10km x 10km around origin
    view_size = 10000.0 
    visible = generate_svg(buildings, svg_path, view_size)
    
    print(f"\n🖼️  Generated Scatter Plot: {svg_path}")
    print(f"   Showing central {view_size/1000:.1f}km area.")
    print(f"   Visible Buildings in View: {visible}")
    
    if visible == 0:
        print("\n⚠️  WARNING: No buildings found near the Origin (0,0).")
        print("   This explains why the center sector bakes are empty.")
        print("   Recommendation: Check manifest coordinates or shift origin to an urban center.")

if __name__ == "__main__":
    main()