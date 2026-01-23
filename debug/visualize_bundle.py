"""
@file scripts/debug/visualize_bundle.py
@stamp 2026-01-23T16:45:00+08:00
@architectural-role Tooling (Debug)
@description Reads a binary 'Vector Bundle' (.pak), extracts the building geometry,
             and renders a high-precision SVG wireframe.
             Updated to color-code geometry by Type ID to verify 'Micro-Cover' baking.
@core-principles
  1. BINARY PARSING: Manually unpacks the GSALBLDG vertex stream (Spec A5.6).
  2. VISUAL VERIFICATION: Uses Type ID from vertex data to assign semantic colors.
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

# Type ID to Hex Color Mapping
TYPE_COLORS = {
    0: "#9E9E9E", # Residential (Grey)
    1: "#795548", # Industrial (Brown)
    2: "#607D8B", # Commercial (Blue Grey)
    3: "#E91E63", # Civic (Pink)
    4: "#2196F3", # Tower (Blue)
    5: "#4CAF50", # Vegetation (Green) - The new Micro-Cover
    99: "#000000" # Unknown
}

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
    """
    Parses raw vertex buffer into styled triangles.
    Returns list of dicts: {'pts': [(x,z)...], 'type': int}
    """
    if not blob: return []
    
    # 1. Read Blob Header (Universal)
    # Magic(8), Ver(2), Type(2), Count(4), Size(4)
    # We just need to skip 32 bytes
    data = blob[32:]
    
    num_verts = len(data) // VERTEX_STRIDE
    triangles = []
    
    for i in range(0, num_verts, 3):
        # Read 3 vertices (1 Triangle)
        tri_pts = []
        b_type = 0
        
        for v in range(3):
            offset = (i + v) * VERTEX_STRIDE
            if offset + VERTEX_STRIDE > len(data): break
            
            chunk = data[offset:offset+VERTEX_STRIDE]
            # Unpack: x, z, h, type, sector, id, nx, nz
            vx, vz, vy, vt, vs, vid, vnx, vnz = struct.unpack(VERTEX_FMT, chunk)
            tri_pts.append((vx, vz))
            
            # Capture type from the first vertex (assuming flat shaded / uniform type per tri)
            if v == 0:
                b_type = vt
            
        if len(tri_pts) == 3:
            triangles.append({
                'pts': tri_pts,
                'type': b_type
            })
            
    return triangles

def generate_svg(triangles, output_path):
    if not triangles:
        print("   ❌ No geometry found to render.")
        return

    # Calculate Bounds
    all_x = [p[0] for t in triangles for p in t['pts']]
    all_z = [p[1] for t in triangles for p in t['pts']]
    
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
    
    # SVG Header
    svg = [f'<svg viewBox="{vb_x} {vb_z} {vb_w} {vb_h}" xmlns="http://www.w3.org/2000/svg" style="background:#111">']
    
    # Legend
    legend_y = vb_z + 5
    svg.append(f'<g transform="translate({vb_x + 5}, {legend_y})">')
    for t_id, color in TYPE_COLORS.items():
        svg.append(f'<rect y="{t_id * 5}" width="4" height="4" fill="{color}" />')
        # Simple text (won't render in all viewers without font, but useful for browsers)
        # svg.append(f'<text x="6" y="{t_id * 5 + 3}" fill="#CCC" font-size="2">Type {t_id}</text>')
    svg.append('</g>')

    # Draw Triangles
    # Sort by type to group draw calls visually (optional, but nice)
    triangles.sort(key=lambda x: x['type'])
    
    for t in triangles:
        pts_str = f"{t['pts'][0][0]:.2f},{t['pts'][0][1]:.2f} {t['pts'][1][0]:.2f},{t['pts'][1][1]:.2f} {t['pts'][2][0]:.2f},{t['pts'][2][1]:.2f}"
        
        fill_col = TYPE_COLORS.get(t['type'], TYPE_COLORS[99])
        
        svg.append(f'  <polygon points="{pts_str}" fill="{fill_col}" stroke="{fill_col}" stroke-width="0.1" opacity="0.9" />')
        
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
    
    # Count stats
    stats = {}
    for t in tris:
        stats[t['type']] = stats.get(t['type'], 0) + 1
        
    print("   📊 Geometry Distribution:")
    for t_id, count in stats.items():
        print(f"      Type {t_id}: {count} tris")
    
    # 3. Render
    svg_name = os.path.basename(pak_path) + ".svg"
    generate_svg(tris, svg_name)

if __name__ == "__main__":
    main()