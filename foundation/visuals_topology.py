"""
@file scripts/foundation/visuals_topology.py
@stamp 2026-01-23T10:00:00+08:00
@architectural-role Business Logic (Topology Analysis)
@description Analyzes open coastline vectors to create closed polygons.
             Implements Stable Endpoint IDs based on geo-coordinates and heading.
             Performs auto-closing heuristics and respects manual overrides.
@core-principles
  1. STABLE IDENTIFIERS: Endpoints are named by Lat_Lon_Heading to allow durable overrides.
  2. TOPOLOGY FIRST: Geometry is closed logically before being rasterized.
  3. OBSERVABILITY: Generates a JSON report and Debug Metadata for visualization.
@api-declaration
  - close_coastlines(manifest, lines, theatre_size_m) -> (closures, report, debug_points)
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import math

# --- CONSTANTS ---
# Auto-close thresholds (in Game Meters)
MAX_GAP_CLOSE = 500.0   # Max gap to auto-bridge (e.g. river mouth)
VIEWPORT_SNAP = 100.0   # Distance to snap to viewport edge

def calculate_bearing(p1, p2):
    """
    Calculates compass bearing from p1 to p2 (0=N, 90=E).
    Inputs are Game Space (X, Z). Z is South (+).
    """
    dx = p2[0] - p1[0]
    dz = p2[1] - p1[1]
    
    # In Game Space: X=East, Z=South.
    # North is Up (-Z).
    angle = math.degrees(math.atan2(dx, -dz)) 
    if angle < 0:
        angle += 360
    return angle

def get_compass_dir(bearing):
    dirs = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']
    idx = int((bearing + 22.5) // 45) % 8
    return dirs[idx]

def generate_endpoint_id(pt, bearing):
    """
    Generates a stable ID: Lat_Lon_Dir
    Uses integer game coordinates for stability.
    """
    d = get_compass_dir(bearing)
    return f"{int(pt[0])}_{int(pt[1])}_{d}"

def get_endpoints(lines):
    """
    Extracts start/end points from a list of LineStrings.
    Returns a list of dicts.
    """
    endpoints = []
    for i, line in enumerate(lines):
        if len(line) < 2: continue
        
        # Start Point (Heading defined by p1 -> p2)
        p_start = line[0]
        p_next = line[min(5, len(line)-1)]
        bearing_s = calculate_bearing(p_next, p_start) # Pointing AWAY from line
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
        bearing_e = calculate_bearing(p_prev, p_end) # Pointing AWAY from line
        id_e = generate_endpoint_id(p_end, bearing_e)
        
        endpoints.append({
            'pt': p_end, 
            'id': id_e, 
            'line_idx': i, 
            'is_start': False, 
            'bearing': bearing_e
        })
        
    return endpoints

def dist_sq(p1, p2):
    return (p1[0]-p2[0])**2 + (p1[1]-p2[1])**2

def extend_to_edge(pt, direction, bounds):
    """
    Creates a point on the viewport edge in the given direction.
    bounds = (min_x, min_z, max_x, max_z)
    """
    min_x, min_z, max_x, max_z = bounds
    x, z = pt
    
    # Simple cardinal projection
    if direction == 'N': return (x, min_z)
    if direction == 'S': return (x, max_z)
    if direction == 'E': return (max_x, z)
    if direction == 'W': return (min_x, z)
    
    # Diagonals (Corner snap)
    if direction == 'NE': return (max_x, min_z)
    if direction == 'NW': return (min_x, min_z)
    if direction == 'SE': return (max_x, max_z)
    if direction == 'SW': return (min_x, max_z)
    
    return pt

def close_coastlines(manifest, lines, theatre_size_m):
    """
    Main Logic. 
    Returns:
        closures (list): Segments bridging gaps.
        report (dict): JSON report data.
        debug_points (list): Metadata for renderer labels.
    """
    endpoints = get_endpoints(lines)
    active_pool = {ep['id']: ep for ep in endpoints}
    
    closures = []
    report = {
        'manual_bridges': [],
        'manual_edges': [],
        'auto_bridges': [],
        'viewport_snaps': [],
        'dangling': []
    }
    
    # Define viewport bounds
    half = theatre_size_m / 2.0
    # Add a small buffer (-5m) to ensure we overlap the mask edge
    bounds = (-half-5, -half-5, half+5, half+5) 
    
    # --- 1. Manual Overrides ---
    overrides = manifest.get('coastline_overrides', [])
    
    for rule in overrides:
        fid = rule.get('id') or rule.get('from') # Support both syntaxes
        
        if fid not in active_pool: continue
        
        start_pt = active_pool[fid]['pt']
        rtype = rule.get('type')
        
        if rtype == 'ignore':
            del active_pool[fid]
            continue
            
        elif rtype == 'edge':
            # "Snap this point to the North edge"
            direction = rule.get('dir')
            if direction:
                end_pt = extend_to_edge(start_pt, direction, bounds)
                closures.append([start_pt, end_pt])
                report['manual_edges'].append(f"{fid} -> {direction}")
                del active_pool[fid]

        elif rtype == 'bridge' or 'to' in rule:
            tid = rule.get('to')
            if tid in active_pool:
                end_pt = active_pool[tid]['pt']
                closures.append([start_pt, end_pt])
                report['manual_bridges'].append(f"{fid} -> {tid}")
                del active_pool[fid]
                del active_pool[tid]

    # --- 2. Auto-Close (Nearest Neighbor) ---
    sorted_ids = sorted(active_pool.keys())
    
    while sorted_ids:
        cid = sorted_ids.pop(0)
        if cid not in active_pool: continue
        
        curr = active_pool[cid]
        best_match = None
        best_dist = float('inf')
        
        # Check against all others
        for oid in sorted_ids:
            if oid not in active_pool: continue
            other = active_pool[oid]
            if curr['line_idx'] == other['line_idx']: continue
            
            d = dist_sq(curr['pt'], other['pt'])
            if d < best_dist:
                best_dist = d
                best_match = oid
        
        real_dist = math.sqrt(best_dist)
        
        # Heuristic: Viewport Snap
        cx, cz = curr['pt']
        # Distance to logical edge (not buffered)
        dist_edge = min(
            abs(cx - (-half)), abs(cx - half),
            abs(cz - (-half)), abs(cz - half)
        )
        
        if dist_edge < VIEWPORT_SNAP:
            # Snap to nearest edge
            snap_pt = list(curr['pt'])
            if abs(cx - (-half)) < VIEWPORT_SNAP: snap_pt[0] = bounds[0] # Min X
            elif abs(cx - half) < VIEWPORT_SNAP: snap_pt[0] = bounds[2]  # Max X
            elif abs(cz - (-half)) < VIEWPORT_SNAP: snap_pt[1] = bounds[1] # Min Z
            elif abs(cz - half) < VIEWPORT_SNAP: snap_pt[1] = bounds[3] # Max Z
            
            closures.append([curr['pt'], tuple(snap_pt)])
            report['viewport_snaps'].append(cid)
            del active_pool[cid]
            
        elif best_match and real_dist < MAX_GAP_CLOSE:
            # Bridge it
            other = active_pool[best_match]
            closures.append([curr['pt'], other['pt']])
            
            flag = "INFO"
            if real_dist > 200: flag = "WARN"
            
            report['auto_bridges'].append({
                'from': cid, 'to': best_match, 'dist': int(real_dist), 'flag': flag
            })
            
            del active_pool[cid]
            del active_pool[best_match]
            if best_match in sorted_ids:
                sorted_ids.remove(best_match)
                
        else:
            # Dangling
            report['dangling'].append(cid)
            # Stays in active_pool for debug rendering

    # Prepare Debug Data
    # We return the original endpoint list, annotated with current status
    debug_points = []
    for ep in endpoints:
        status = 'closed'
        if ep['id'] in active_pool:
            status = 'dangling'
        debug_points.append({
            'pt': ep['pt'],
            'id': ep['id'],
            'status': status
        })
            
    return closures, report, debug_points