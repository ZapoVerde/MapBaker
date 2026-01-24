"""
@file scripts/baking/geom/meshing.py
@stamp 2026-01-24T14:40:00Z
@architectural-role Geometry Sub-System
@description Handles the mathematical generation of 3D building geometry.
             Responsible for polygon triangulation, wall extrusion, normal vector
             calculation, and binary vertex packing.
@core-principles
  1. ROBUST TESSELLATION: Uses mapbox_earcut to handle complex polygons with holes.
  2. CORRECT WINDING: Enforces Counter-Clockwise (CCW) winding for correct normal generation.
  3. BINARY PACKING: Directly produces byte-aligned data matching the A5 GPU spec.
  4. FAIL LOUD: Errors in triangulation must bubble up for debugging.
@api-declaration
  - generate_mesh(polygon, height, b_type, b_id, sector_grid_params) -> list[bytes]
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import math
import struct
import numpy as np
import mapbox_earcut as earcut

# --- CONSTANTS ---
# A5.6 Vertex Layout: x(f), z(f), h(f), type(B), sector(B), id(H), nx(f), nz(f)
# Stride: 4+4+4+1+1+2+4+4 = 24 bytes
VERTEX_FORMAT = '<fffBBHff' 
VERTEX_STRIDE = 24

def generate_mesh(polygon, height, b_type, b_id, sector_grid_params):
    """
    Generates a complete 3D prism (Floor + Walls + Roof) for a given footprint.

    Args:
        polygon (shapely.geometry.Polygon): The clipped building footprint.
        height (float): Roof altitude in meters.
        b_type (int): Building Type ID (0-4).
        b_id (int): Local Building ID (0-65535).
        sector_grid_params (tuple): (min_x, min_z, width, depth) for Sector ID calculation.

    Returns:
        list[bytes]: A list of packed vertex structs ready for writing to disk.
    """
    vertices = []
    
    # 1. Extract Coordinates
    # Shapely exterior includes the closing point; we remove it for Earcut.
    exterior = list(polygon.exterior.coords)
    if len(exterior) < 4: 
        return [] # Needs at least 3 points + closing point
    
    rings = [exterior[:-1]] 
    for interior in polygon.interiors:
        rings.append(list(interior.coords)[:-1])
    
    # Flatten for Earcut [x0, y0, x1, y1...]
    flat_coords = []
    ring_ends = [] # CHANGED: The binding expects Ring End Indices, not Hole Starts.
    
    for ring in rings:
        for pt in ring:
            flat_coords.extend([pt[0], pt[1]])
        
        # Record the cumulative vertex count (index where this ring ends)
        # len(flat_coords) is total floats. Divide by 2 to get vertex count.
        ring_ends.append(len(flat_coords) // 2)
            
    # 2. Triangulate Caps (Roof & Floor)
    # Ensure C-Contiguous layout and correct types for the C-binding.
    # mapbox_earcut expects:
    # arg0: ndarray[dtype=float32, shape=(*, 2)]
    # arg1: ndarray[dtype=uint32, shape=(*)] containing END INDICES of each ring
    verts_arr = np.ascontiguousarray(np.array(flat_coords, dtype=np.float32).reshape(-1, 2))
    ends_arr = np.ascontiguousarray(np.array(ring_ends, dtype=np.uint32))
    
    tri_indices = earcut.triangulate_float32(verts_arr, ends_arr)

    # --- Helper: Binary Packer ---
    def add_vert(x, z, y, nx, nz):
        # Calculate Sector ID (0-63) relative to the building's own bounding box
        safe_w = sector_grid_params[2] if sector_grid_params[2] > 0 else 1.0
        safe_d = sector_grid_params[3] if sector_grid_params[3] > 0 else 1.0
        
        sx = int(((x - sector_grid_params[0]) / safe_w) * 8)
        sz = int(((z - sector_grid_params[1]) / safe_d) * 8)
        
        sx = max(0, min(7, sx))
        sz = max(0, min(7, sz))
        sector = sz * 8 + sx
        
        vertices.append(struct.pack(VERTEX_FORMAT, x, z, y, b_type, sector, b_id, nx, nz))

    # 3. Generate Roof (y = height)
    # Normal is Up (0, 1, 0) -> nx=0, nz=0
    for i in tri_indices:
        idx = i * 2
        vx, vz = flat_coords[idx], flat_coords[idx+1]
        add_vert(vx, vz, height, 0.0, 0.0) 
        
    # 4. Generate Floor (y = 0)
    # Normal is Down (0, -1, 0) -> nx=0, nz=0
    # Winding order reversed (reversed iteration) to face downwards
    for i in reversed(tri_indices):
        idx = i * 2
        vx, vz = flat_coords[idx], flat_coords[idx+1]
        add_vert(vx, vz, 0.0, 0.0, 0.0)

    # 5. Generate Walls (Extrusion)
    # Create quads between adjacent points in the rings
    for ring in rings:
        l = len(ring)
        for i in range(l):
            p1 = ring[i]
            p2 = ring[(i + 1) % l]
            
            # Edge Vector
            dx = p2[0] - p1[0]
            dz = p2[1] - p1[1]
            
            # Normal Logic:
            # If Edge is (1, 0) [East], Normal is (0, -1) [North/Negative Z].
            nx = dz
            nz = -dx
            
            length = math.sqrt(nx*nx + nz*nz)
            if length > 0:
                nx /= length
                nz /= length
            
            # Quad Generation (2 Triangles)
            # Triangle 1: Bottom-Left -> Bottom-Right -> Top-Left
            add_vert(p1[0], p1[1], 0.0, nx, nz) # Floor 1
            add_vert(p2[0], p2[1], 0.0, nx, nz) # Floor 2
            add_vert(p1[0], p1[1], height, nx, nz) # Roof 1
            
            # Triangle 2: Bottom-Right -> Top-Right -> Top-Left
            add_vert(p2[0], p2[1], 0.0, nx, nz) # Floor 2
            add_vert(p2[0], p2[1], height, nx, nz) # Roof 2
            add_vert(p1[0], p1[1], height, nx, nz) # Roof 1
            
    return vertices