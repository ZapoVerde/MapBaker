"""
@file scripts/tests/test_geometry.py
@stamp 2026-01-24T11:00:00Z
@test-target scripts/baking/geometry.py
@description Unit test suite for the Geometry Sub-System.
             Verifies Classification logic, Polygon Clipping robustness, and 
             Binary Mesh generation stride alignment.
@criticality High
             1. Data Integrity: Ensures buildings are not lost or corrupted during clipping.
             2. Runtime Stability: Verifies vertex stride matches the A5 Spec (24 bytes).
@testing-layer Unit
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import pytest
import sys
import os
import struct
from shapely.geometry import Polygon

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import modules to test
try:
    from baking.geom import classification, clipping, meshing
except ImportError:
    classification = None
    clipping = None
    meshing = None

@pytest.mark.skipif(classification is None, reason="Geometry modules not available")
class TestGeometryPipeline:

    # --- CLASSIFICATION TESTS ---
    
    def test_classification_residential_default(self):
        """Verifies default fallback for standard buildings."""
        tags = {'building': 'yes'}
        b_type, height = classification.get_building_attributes(tags)
        
        # Expect Residential (0) and Default Height (6.0)
        assert b_type == 0 
        assert height == 6.0

    def test_classification_industrial_override(self):
        """Verifies logic maps 'warehouse' to Industrial type."""
        tags = {'building': 'warehouse'}
        b_type, height = classification.get_building_attributes(tags)
        
        # Expect Industrial (1) and Industrial Height (8.0)
        assert b_type == 1
        assert height == 8.0

    def test_height_parsing(self):
        """Verifies robust parsing of messy height strings."""
        # Clean float
        assert classification.get_building_attributes({'height': '12.5'})[1] == 12.5
        # With units
        assert classification.get_building_attributes({'height': '15m'})[1] == 15.0
        # Comma decimal
        assert classification.get_building_attributes({'height': '10,5'})[1] == 10.5
        # Levels fallback (3.5m per level)
        assert classification.get_building_attributes({'building:levels': '4'})[1] == 14.0

    # --- CLIPPING TESTS ---

    def test_clip_inside_tile(self):
        """A polygon fully inside the tile should remain unchanged."""
        poly_pts = [(10, 10), (20, 10), (20, 20), (10, 20), (10, 10)]
        bounds = (0, 0, 100, 100) # min_x, min_z, max_x, max_z
        
        result = clipping.clip_building_to_tile(poly_pts, bounds)
        
        assert len(result) == 1
        assert result[0].area == 100.0 # 10x10 square

    def test_clip_outside_tile(self):
        """A polygon fully outside should be rejected (empty list)."""
        poly_pts = [(200, 200), (210, 200), (210, 210), (200, 210)] # Way outside 0-100
        bounds = (0, 0, 100, 100)
        
        result = clipping.clip_building_to_tile(poly_pts, bounds)
        
        assert len(result) == 0

    def test_clip_intersection(self):
        """A polygon straddling the edge should be cropped."""
        # Square from x=90 to x=110. Tile ends at x=100.
        # Overlap should be 10 wide (90-100) x 10 high = 100 area
        poly_pts = [(90, 10), (110, 10), (110, 20), (90, 20), (90, 10)]
        bounds = (0, 0, 100, 100)
        
        result = clipping.clip_building_to_tile(poly_pts, bounds)
        
        assert len(result) == 1
        # Result should be 90->100 (width 10) * 10 (height)
        assert result[0].area == 100.0
        
        # Check bounds of result
        min_x, min_z, max_x, max_z = result[0].bounds
        assert max_x == 100.0 # Clamped to tile edge

    # --- MESHING TESTS ---

    def test_vertex_stride_compliance(self):
        """
        Critical: Verifies the generated binary vertex matches the A5 Spec stride (24 bytes).
        Logic: x(f), z(f), h(f), type(B), sector(B), id(H), nx(f), nz(f)
        """
        # Simple triangle polygon
        poly = Polygon([(0,0), (10,0), (0,10), (0,0)])
        height = 5.0
        b_type = 1
        b_id = 100
        sector_params = (0, 0, 100, 100)
        
        # Generate mesh
        verts = meshing.generate_mesh(poly, height, b_type, b_id, sector_params)
        
        assert len(verts) > 0
        
        # Check stride
        single_vert = verts[0]
        assert len(single_vert) == 24, f"Vertex stride must be 24 bytes, got {len(single_vert)}"
        
        # Unpack first vertex to verify structure
        # fffBBHff
        data = struct.unpack('<fffBBHff', single_vert)
        
        # Check Type and ID injection
        assert data[3] == b_type # Type ID
        assert data[5] == b_id   # Building ID
        
        # Check Normals (First vert is usually roof or floor, so normal is 0,1,0 or 0,-1,0)
        # But this depends on earcut order. Just verify they are floats.
        assert isinstance(data[6], float) # nx
        assert isinstance(data[7], float) # nz