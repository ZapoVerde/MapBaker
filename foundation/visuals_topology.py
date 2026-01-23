
"""
 @file scripts/foundation/visuals_topology.py
 @stamp 2026-01-23T11:23:00+08:00
 @architectural-role Business Logic (Topology Analysis)
 @description Analyzes linear vectors (coastlines, rivers) to resolve gaps and extensions.
              Uses a generalized override system to bridge fragmented segments or 
              project them to the theatre edges.
 @core-principles
   1. STABLE IDENTIFIERS: Endpoints are named by Lat_Lon_Heading for durable manifest overrides.
   2. TOPOLOGY FIRST: Fixes geometric connectivity before rasterization.
   3. OVERSHOOT SEALING: Projects lines well beyond bounds to ensure clean visual clipping.
 @api-declaration
   - process_linear_topology(lines, overrides, theatre_size_m) -> (closures, debug_points)
   - close_coastlines(manifest, lines, theatre_size_m) -> (closures, report, debug_points)
 @contract
   assertions:
     purity: pure
     state_ownership: none
     external_io: none
"""

import math

# --- CONSTANTS ---
# Distance to snap to viewport edge for automatic sealing (in Game Meters)
VIEWPORT_SNAP = 250.0   

# Massive overshoot for manual edge extensions to ensure the line crosses 
# the boundary even if there are projection/precision wobbles.
EDGE_OVERSHOOT = 5000.0

def calculate_bearing(p1, p2):
    """Calculates compass bearing from p1 to p2 (0=N, 90=E)."""
    dx = p2[0] - p1[0]
    dz = p2[1] - p1[1]
    angle = math.degrees(math.atan2(dx, -dz)) 
    if angle < 0:
        angle += 360
    return angle

def get_compass_dir(bearing):
    dirs = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']
    idx = int((bearing + 22.5) // 45) % 8
    return dirs[idx]

def generate_endpoint_id(pt, bearing):
    """Generates a stable ID: CoordX_CoordZ_Dir"""
    d = get_compass_dir(bearing)
    return f"{int(pt[0])}_{int(pt[1])}_{d}"

def get_endpoints(lines):
    """Extracts start/end points from a list of LineStrings."""
    endpoints = []
    for i, line in enumerate(lines):
        if len(line) < 2: continue
        
        # Start Point
        p_start = line[0]
        p_next = line[min(5, len(line)-1)]
        bearing_s = calculate_bearing(p_next, p_start) 
        id_s = generate_endpoint_id(p_start, bearing_s)
        
        endpoints.append({
            'pt': p_start, 
            'id': id_s, 
            'line_idx': i, 
            'is_start': True,
            'bearing': bearing_s
        })
        
        # End Point
        p_end = line[-1]
        p_prev = line[-min(5, len(line))]
        bearing_e = calculate_bearing(p_prev, p_end) 
        id_e = generate_endpoint_id(p_end, bearing_e)
        
        endpoints.append({
            'pt': p_end, 
            'id': id_e, 
            'line_idx': i, 
            'is_start': False, 
            'bearing': bearing_e
        })
        
    return endpoints

def extend_to_edge(pt, direction, bounds):
    """Creates a point far outside the viewport in the given direction."""
    min_x, min_z, max_x, max_z = bounds
    x, z = pt
    
    if direction == 'N': return (x, min_z - EDGE_OVERSHOOT)
    if direction == 'S': return (x, max_z + EDGE_OVERSHOOT)
    if direction == 'E': return (max_x + EDGE_OVERSHOOT, z)
    if direction == 'W': return (min_x - EDGE_OVERSHOOT, z)
    if direction == 'NE': return (max_x + EDGE_OVERSHOOT, min_z - EDGE_OVERSHOOT)
    if direction == 'NW': return (min_x - EDGE_OVERSHOOT, min_z - EDGE_OVERSHOOT)
    if direction == 'SE': return (max_x + EDGE_OVERSHOOT, max_z + EDGE_OVERSHOOT)
    if direction == 'SW': return (min_x - EDGE_OVERSHOOT, max_z + EDGE_OVERSHOOT)
    
    return pt

def process_linear_topology(lines, overrides, theatre_size_m):
    """
    Generalized topology processor for linear features (Rivers, Roads).
    Returns manually bridged segments and a list of all endpoint metadata for debugging.
    """
    endpoints = get_endpoints(lines)
    active_pool = {ep['id']: ep for ep in endpoints}
    closures = []
    
    half = theatre_size_m / 2.0
    bounds = (-half, -half, half, half)

    for rule in overrides:
        fid = rule.get('id') or rule.get('from')
        if fid not in active_pool: continue
        
        start_pt = active_pool[fid]['pt']
        rtype = rule.get('type')
        
        if rtype == 'ignore':
            del active_pool[fid]
        
        elif rtype == 'edge':
            direction = rule.get('dir')
            if direction:
                end_pt = extend_to_edge(start_pt, direction, bounds)
                closures.append([start_pt, end_pt])
                del active_pool[fid]

        elif rtype == 'bridge' or 'to' in rule:
            tid = rule.get('to')
            if tid in active_pool:
                end_pt = active_pool[tid]['pt']
                closures.append([start_pt, end_pt])
                del active_pool[fid]
                del active_pool[tid]

    # Return debug info for ALL original points so user can find the IDs
    debug_points = []
    for ep in endpoints:
        status = 'closed' if ep['id'] not in active_pool else 'dangling'
        debug_points.append({
            'pt': ep['pt'],
            'id': ep['id'],
            'status': status
        })

    return closures, debug_points

def close_coastlines(manifest, lines, theatre_size_m):
    """
    Specialized wrapper for coastlines that includes automatic viewport snapping.
    """
    overrides = manifest.get('coastline_overrides', [])
    closures, debug_points = process_linear_topology(lines, overrides, theatre_size_m)
    
    # Track which points were already closed by manual rules
    active_ids = {dp['id'] for dp in debug_points if dp['status'] == 'dangling'}
    
    half = theatre_size_m / 2.0
    bounds = (-half, -half, half, half)
    viewport_snaps = []
    
    # Perform automatic snapping for remaining dangling points
    for dp in debug_points:
        if dp['id'] not in active_ids: continue
        
        cx, cz = dp['pt']
        dist_n = abs(cz - bounds[1])
        dist_s = abs(cz - bounds[3])
        dist_w = abs(cx - bounds[0])
        dist_e = abs(cx - bounds[2])
        
        dist_min = min(dist_n, dist_s, dist_w, dist_e)
        
        if dist_min < VIEWPORT_SNAP:
            if dist_min == dist_n: snap_pt = (cx, bounds[1] - EDGE_OVERSHOOT)
            elif dist_min == dist_s: snap_pt = (cx, bounds[3] + EDGE_OVERSHOOT)
            elif dist_min == dist_w: snap_pt = (bounds[0] - EDGE_OVERSHOOT, cz)
            else: snap_pt = (bounds[2] + EDGE_OVERSHOOT, cz)
            
            closures.append([dp['pt'], snap_pt])
            dp['status'] = 'closed'
            viewport_snaps.append(dp['id'])

    report = {
        'manual_count': len(overrides),
        'viewport_snaps': viewport_snaps,
        'dangling': [dp['id'] for dp in debug_points if dp['status'] == 'dangling']
    }
            
    return closures, report, debug_points