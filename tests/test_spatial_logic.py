"""
@file scripts/tests/test_spatial_logic.py
@stamp 2026-01-24T15:00:00Z
@test-target scripts/baking/spatial.py
@test-target scripts/baking/rubble.py
@description Unit tests for the Procedural Logic layer.
             Verifies that spatial indexing correctly bins objects across tile boundaries
             and that rubble generation is 100% deterministic based on seed data.
@criticality High
             1. Physics Consistency: If spatial hashing fails, objects vanish or duplicate at tile borders.
             2. Simulation Determinism: If rubble isn't deterministic, clients desync.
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
from unittest.mock import patch

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from baking import spatial, rubble
    import config
except ImportError:
    spatial = None
    rubble = None
    config = None

@pytest.mark.skipif(spatial is None, reason="Baking modules not available")
class TestSpatialIndexing:
    
    def test_single_tile_containment(self):
        """
        Verifies that an object fully inside a tile is indexed only to that tile.
        """
        # Theatre Size 1000m, 10x10 Grid -> Tile Size 100m.
        # Center is 0,0. 
        # Grid range: -500 to +500.
        # Grid 0,0 is top-left (-500, -500).
        # Center tile (approx) is 5,5.
        
        theatre_size = 1000.0
        grid_divs = 10
        
        # Object at 10, 10 (Near center)
        # 10m is definitely inside the center-ish tiles.
        # Let's calculate expected index manually for robust check.
        # Tile Size = 100.
        # World -500 to 500.
        # 10 maps to (10 + 500) / 100 = 5.1 -> Index 5.
        
        obj = {'id': 1, 'pts': [(10, 10), (20, 10), (20, 20)]} # Small triangle
        vectors = {'buildings': [obj]}
        
        index = spatial.index_vectors(vectors, grid_divs, theatre_size)
        
        # Should be in (5, 5)
        assert (5, 5) in index
        assert len(index[(5, 5)]['buildings']) == 1
        
        # Should NOT be in neighbors
        assert (4, 5) not in index
        assert (6, 5) not in index

    def test_boundary_straddle(self):
        """
        Verifies that an object crossing a tile border appears in BOTH tiles.
        """
        theatre_size = 1000.0
        grid_divs = 10
        tile_size = 100.0
        
        # Border between tile 5 and 6 is at x=100 relative to center?
        # Map: -500..0..500.
        # Index 0: -500 to -400.
        # Index 5: 0 to 100.
        # Index 6: 100 to 200.
        
        # Object spans 90 to 110. Crosses the line at 100.
        obj = {'id': 2, 'pts': [(90, 0), (110, 0), (100, 10)]}
        vectors = {'buildings': [obj]}
        
        index = spatial.index_vectors(vectors, grid_divs, theatre_size)
        
        # Must be in 5 (0..100) AND 6 (100..200)
        assert (5, 5) in index
        assert (6, 5) in index
        
        # Verify content
        assert index[(5, 5)]['buildings'][0]['id'] == 2
        assert index[(6, 5)]['buildings'][0]['id'] == 2

    def test_mega_object_span(self):
        """
        Verifies that a large object (e.g. long road) is indexed in all covered tiles.
        """
        theatre_size = 1000.0
        grid_divs = 10
        
        # Road from -450 (Tile 0) to 450 (Tile 9)
        obj = {'id': 99, 'pts': [(-450, 0), (450, 0)]}
        vectors = {'roads': [obj]}
        
        index = spatial.index_vectors(vectors, grid_divs, theatre_size)
        
        # Should be in Tile 0, 1, 2... 9 along the X axis (Y=5)
        for x in range(10):
            assert (x, 5) in index, f"Missing road segment in tile {x},5"
            assert len(index[(x, 5)]['roads']) == 1

@pytest.mark.skipif(rubble is None, reason="Baking modules not available")
class TestRubbleDeterminism:
    
    def test_deterministic_output(self):
        """
        The 'Baked Determinism' Check (A5 Spec).
        Verifies that running generation twice with the same inputs produces byte-identical results.
        """
        # 1. Setup Mock Input
        # A simple 10x10 square building
        meta = [{
            'id': 101,
            'center_x': 0.0, 'center_z': 0.0,
            'radius': 7.0,
            'area': 100.0,
            'pts': [(-5,-5), (5,-5), (5,5), (-5,5), (-5,-5)], # Closed loop
            'bounds': (-5, -5, 5, 5)
        }]
        
        # 2. Run Twice
        # Note: generate_rubble modifies the list in-place (adding offsets).
        # We must copy input to ensure isolation.
        import copy
        input_a = copy.deepcopy(meta)
        input_b = copy.deepcopy(meta)
        
        result_a = rubble.generate_rubble(input_a)
        result_b = rubble.generate_rubble(input_b)
        
        # 3. Assert Byte Equality
        assert result_a == result_b, "Rubble generation is non-deterministic!"
        assert len(result_a) > 0, "No rubble generated."

    def test_seed_sensitivity(self):
        """
        Verifies that changing the Building ID changes the output.
        """
        meta_1 = [{
            'id': 101, # ID A
            'center_x': 0.0, 'center_z': 0.0,
            'radius': 7.0, 'area': 100.0,
            'pts': [(-5,-5), (5,-5), (5,5), (-5,5)],
            'bounds': (-5, -5, 5, 5)
        }]
        
        meta_2 = [{
            'id': 102, # ID B (Different)
            'center_x': 0.0, 'center_z': 0.0,
            'radius': 7.0, 'area': 100.0,
            'pts': [(-5,-5), (5,-5), (5,5), (-5,5)],
            'bounds': (-5, -5, 5, 5)
        }]
        
        res_1 = rubble.generate_rubble(meta_1)
        res_2 = rubble.generate_rubble(meta_2)
        
        assert res_1 != res_2, "Different IDs produced identical RNG sequences!"

    def test_containment_unpack(self):
        """
        Verifies that generated points actually fall within the bounds.
        Unpacks the binary result to check values.
        """
        # 1. Setup Input
        # Small building 4x4 centered at 0,0. Bounds -2 to 2.
        meta = [{
            'id': 500,
            'center_x': 0.0, 'center_z': 0.0,
            'radius': 3.0, 'area': 16.0,
            'pts': [(-2,-2), (2,-2), (2,2), (-2,2)],
            'bounds': (-2, -2, 2, 2)
        }]
        
        # 2. Generate
        blob = rubble.generate_rubble(meta)
        
        # 3. Unpack and Check
        # Stride is 20 bytes: x(f), z(f), rot(f), scale(f), type(B), pad(3x)
        stride = 20
        count = len(blob) // stride
        
        assert count > 0
        
        for i in range(count):
            chunk = blob[i*stride : (i+1)*stride]
            # Offsets are float32
            off_x, off_z = struct.unpack('<ff', chunk[:8])
            
            # Since center is 0,0, offset is the position.
            # Must be within -2 to 2
            assert -2.0 <= off_x <= 2.0, f"Point X {off_x} outside bounds"
            assert -2.0 <= off_z <= 2.0, f"Point Z {off_z} outside bounds"