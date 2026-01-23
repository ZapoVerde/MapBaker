"""
@file scripts/debug/visualize_bundle.py
@stamp 2025-12-30T16:00:00+08:00
@architectural-role Tooling (Debug)
@description Reads a binary 'Vector Bundle' (.pak), extracts the building geometry,
             and renders a high-precision SVG wireframe.
             Used to verify that binary assets can be successfully parsed and rendered.
@core-principles
  1. BINARY PARSING: Manually unpacks the GSALBLDG vertex stream (Spec A5.6).
  2. VISUAL VERIFICATION: If the SVG looks like buildings, the bake worked.
  3. NO EXTERNAL DEPENDENCIES: Uses standard python libraries + binary_utils.
@contract
  assertions:
    purity: read-only
    state_ownership: none
    external_io: [file_read, file_write, stdout]
"""

import os
import sys
import struct
import math

# Ensure imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import binary_utils

# --- CONSTANTS ---
# From scripts/baking/geom/meshing.py
# Layout: x(f), z(f), h(f), type(B), sector(B), id(H), nx(f), nz(f)
VERTEX_FMT = '<fffBBHff'
VERTEX_STRIDE = 24

def read_bundle_payload(pak_path, target_name):
    """Extracts a specific binary blob from the bundle."""
    with open(pak_path, 'rb') as f:
        # 1. Read Header
        header = binary_utils.read_header(f)
        count = header[3]
        
        # 2. Scan Index (Starts at 32)
        f.seek(32)
        for _ in range(count):
            # VPAK Entry: name(32s), offset(I), length(I), pad(8x)
            entry = f.read(48)
            name_bytes, offset, length = struct.unpack('<32sII8x', entry)
            name = name_bytes.rstrip(b'\x00').decode('utf-8')
            
            if name == target_name:
                f.seek(offset)
                return f.read(length)
    return None

def parse_buildings(blob):
    """Parses raw vertex buffer into triangles."""
    if not blob: return []
    
    # 1. Read Blob Header (Universal)
    # Magic(8), Ver(2), Type(2), Count(4), Size(4)
    # We just need to skip 32 bytes
    data = blob[32:]
    
    num_verts = len(data) // VERTEX_STRIDE
    triangles = []
    
    for i in range(0, num_verts, 3):
        # Read 3 vertices (1 Triangle)
        tri = []
        for v in range(3):
            offset = (i + v) * VERTEX_STRIDE
            if offset + VERTEX_STRIDE > len(data): break
            
            chunk = data[offset:offset+VERTEX_STRIDE]
            vx, vz, vy, _, _, _, _, _ = struct.unpack(VERTEX_FMT, chunk)
            tri.append((vx, vz))
            
        if len(tri) == 3:
            triangles.append(tri)
            
    return triangles

def generate_svg(triangles, output_path):
    if not triangles:
        print("   ❌ No geometry found to render.")
        return

    # Calculate Bounds
    all_x = [p[0] for t in triangles for p in t]
    all_z = [p[1] for t in triangles for p in t]
    
    min_x, max_x = min(all_x), max(all_x)
    min_z, max_z = min(all_z), max(all_z)
    
    width = max_x - min_x
    height = max_z - min_z
    
    # Padding
    pad = 10.0
    vb_w = width + (pad * 2)
    vb_h = height + (pad * 2)
    vb_x = min_x - pad
    vb_z = min_z - pad
    
    print(f"   📐 Bounds: X[{min_x:.1f} : {max_x:.1f}] Z[{min_z:.1f} : {max_z:.1f}]")
    
    # SVG Header (Flip Y because Z grows down, but SVG Y grows down... wait.
    # In Game: Z+ is South (Down). In SVG: Y+ is Down. 
    # So Game Z maps directly to SVG Y.
    
    svg = [f'<svg viewBox="{vb_x} {vb_z} {vb_w} {vb_h}" xmlns="http://www.w3.org/2000/svg" style="background:#111">']
    
    # Draw Triangles
    for t in triangles:
        pts = f"{t[0][0]:.2f},{t[0][1]:.2f} {t[1][0]:.2f},{t[1][1]:.2f} {t[2][0]:.2f},{t[2][1]:.2f}"
        svg.append(f'  <polygon points="{pts}" fill="#4CAF50" stroke="#2E7D32" stroke-width="0.2" opacity="0.8" />')
        
    svg.append('</svg>')
    
    with open(output_path, 'w') as f:
        f.write('\n'.join(svg))
        
    print(f"   🖼️  Saved visualization to: {output_path}")

def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/debug/visualize_bundle.py <path_to_pak>")
        return
        
    pak_path = sys.argv[1]
    
    if not os.path.exists(pak_path):
        print(f"❌ File not found: {pak_path}")
        return

    print(f"🔍 Visualizing: {os.path.basename(pak_path)}")
    
    # 1. Extract
    blob = read_bundle_payload(pak_path, "buildings.bin")
    if not blob:
        print("   ❌ buildings.bin not found in bundle.")
        return
        
    # 2. Parse
    tris = parse_buildings(blob)
    print(f"   🧩 Parsed {len(tris)} triangles.")
    
    # 3. Render
    svg_name = os.path.basename(pak_path) + ".svg"
    generate_svg(tris, svg_name)

if __name__ == "__main__":
    main()