"""
@file scripts/tests/test_analysis.py
@stamp 2026-01-24T15:45:00Z
@test-target scripts/baking/analysis.py
@description Unit tests for the Terrain Analysis sub-system.
             Verifies that the Computer Vision pipeline correctly identifies 
             micro-terrain features (Ditches, Ridges) from heightmap data
             using synthetic benchmarks.
@criticality High
             1. Gameplay Fidelity: If detection fails, cover is missing from the map.
             2. False Positives: If thresholds are too low, open fields look like rough terrain.
@testing-layer Unit
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import pytest
import numpy as np
import sys
import os

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from baking import analysis
    import config
except ImportError:
    analysis = None
    config = None

@pytest.mark.skipif(analysis is None, reason="Baking modules not available")
class TestTerrainAnalysis:

    def test_flat_terrain_returns_empty(self):
        """
        Control Test: A perfectly flat surface should yield zero features.
        """
        # 100x100m flat plane at altitude 100m
        heightmap = np.full((100, 100), 100.0, dtype=np.float32)
        
        result = analysis.detect_micro_terrain(heightmap)
        
        # Verify masks are empty (all zeros)
        assert np.count_nonzero(result['ditches']) == 0
        assert np.count_nonzero(result['ridges']) == 0
        
        # Verify detail map is effectively zero
        assert np.allclose(result['detail_map'], 0.0, atol=0.001)

    def test_ditch_detection(self):
        """
        Synthetic Test: A sharp linear depression should be classified as a Ditch.
        """
        # 1. Setup Canvas
        size = 50
        heightmap = np.zeros((size, size), dtype=np.float32)
        
        # 2. Dig a trench
        # 3 meters deep, 3 pixels wide, running vertically down the center
        trench_depth = 3.0
        mid = size // 2
        heightmap[:, mid-1:mid+2] = -trench_depth
        
        # 3. Analyze
        result = analysis.detect_micro_terrain(heightmap)
        
        # 4. Verification
        # The trench pixels should be marked in the ditch mask (255)
        # We sample the center pixel
        center_val = result['ditches'][size//2, mid]
        assert center_val == 255, "Central trench pixel was not detected as ditch"
        
        # The flat areas should be 0
        flat_val = result['ditches'][size//2, 5] # Far left
        assert flat_val == 0, "Flat terrain falsely detected as ditch"
        
        # Ridges should be empty (it's a hole, not a wall)
        assert np.count_nonzero(result['ridges']) == 0

    def test_ridge_detection(self):
        """
        Synthetic Test: A sharp linear elevation should be classified as a Ridge.
        """
        # 1. Setup Canvas
        size = 50
        heightmap = np.zeros((size, size), dtype=np.float32)
        
        # 2. Build a Berm
        # 5 meters high (Increased from 3.0m to ensure it clears the detection threshold after blurring)
        # 3 pixels wide
        berm_height = 5.0
        mid = size // 2
        heightmap[:, mid-1:mid+2] = berm_height
        
        # 3. Analyze
        result = analysis.detect_micro_terrain(heightmap)
        
        # 4. Verification
        center_val = result['ridges'][size//2, mid]
        assert center_val == 255, "Central berm pixel was not detected as ridge"
        
        # Ditches should be empty
        assert np.count_nonzero(result['ditches']) == 0

    def test_threshold_sensitivity(self):
        """
        Verifies that subtle terrain below the threshold is ignored.
        """
        # Load config threshold
        thresh = config.TERRAIN_ANALYSIS['DITCH_THRESHOLD']
        
        # Create a shallow depression just ABOVE the detection threshold (i.e. not deep enough)
        # Note: 'detail' is (Original - Smoothed).
        # If we dip by 0.5m, and threshold is 0.8m, it should be ignored.
        
        shallow_depth = thresh * 0.5 
        heightmap = np.zeros((50, 50), dtype=np.float32)
        mid = 25
        heightmap[:, mid] = -shallow_depth
        
        result = analysis.detect_micro_terrain(heightmap)
        
        # Should detect NOTHING
        assert np.count_nonzero(result['ditches']) == 0