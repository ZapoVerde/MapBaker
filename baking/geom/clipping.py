"""
@file scripts/baking/geom/clipping.py
@stamp 2025-12-24T22:35:00Z
@architectural-role Geometry Sub-System
@description Handles spatial processing of building footprints.
             Responsible for AABB overlap checks, polygon validation,
             tile boundary intersection, and artifact filtering.
@core-principles
1. FAST REJECTION: Uses AABB checks before expensive boolean operations.
2. ROBUSTNESS: Handles invalid input geometries via `shapely.validation.make_valid`.
3. FRAGMENTATION: Correctly handles buildings split into multiple pieces (MultiPolygons).
"""

from shapely.geometry import Polygon, box
from shapely.validation import make_valid

# Minimum area in square meters to retain a building fragment.
# Fragments smaller than this are considered visual noise/artifacts.
MIN_FRAGMENT_AREA = 5.0

def clip_building_to_tile(raw_pts, tile_bounds):
    """
    Clips a raw building footprint to the specified tile boundaries.

    Args:
        raw_pts (list[tuple]): List of (x, z) coordinates defining the footprint.
        tile_bounds (tuple): (min_x, min_z, max_x, max_z) of the target tile.

    Returns:
        list[shapely.geometry.Polygon]: A list of valid, clipped polygon fragments.
                                        Returns empty list if no intersection.
    """
    min_x, min_z, max_x, max_z = tile_bounds

    # 1. Fast AABB Rejection
    # Extract coordinate lists for min/max check
    xs = [p[0] for p in raw_pts]
    zs = [p[1] for p in raw_pts]

    # If building is completely outside tile bounds, skip immediately
    if max(xs) < min_x or min(xs) > max_x or max(zs) < min_z or min(zs) > max_z:
        return []

    # 2. Polygon Creation & Validation
    try:
        poly = Polygon(raw_pts)
        if not poly.is_valid:
            poly = make_valid(poly)
            # If make_valid returns a MultiPolygon or Collection, simplify logic
            # by strictly taking Polygons or MultiPolygons, ignoring lines/points.
            if poly.geom_type not in ['Polygon', 'MultiPolygon']:
                return []
    except Exception:
        # If Shapely fails to even create the geometry, drop it.
        return []

    # 3. Intersection (The "Clip")
    tile_poly = box(min_x, min_z, max_x, max_z)
    try:
        clipped = poly.intersection(tile_poly)
    except Exception:
        return []

    if clipped.is_empty:
        return []

    # 4. Result Normalization
    # Intersection might return a Polygon, MultiPolygon, or GeometryCollection.
    polys_to_process = []
    
    if clipped.geom_type == 'Polygon':
        polys_to_process.append(clipped)
    elif clipped.geom_type == 'MultiPolygon':
        polys_to_process.extend(clipped.geoms)
    elif clipped.geom_type == 'GeometryCollection':
        for geom in clipped.geoms:
            if geom.geom_type == 'Polygon':
                polys_to_process.append(geom)

    # 5. Artifact Filtering
    valid_fragments = []
    for piece in polys_to_process:
        # Skip tiny slivers created by the clip operation
        if piece.area >= MIN_FRAGMENT_AREA:
            valid_fragments.append(piece)

    return valid_fragments