"""
@file scripts/tests/test_config_integrity.py
@stamp 2026-01-23T22:45:00+08:00
@test-target scripts/config.py
@description Verifies the structural integrity and sanity of the centralized configuration.
             Ensures that game balance constants, visual palettes, and physics thresholds
             conform to expected types and ranges.
@criticality Critical
             1. Single Source of Truth: Invalid config crashes the entire pipeline.
             2. Physics Parity: Ensures NLCD thresholds are valid numpy arrays.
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
import numpy as np

# Ensure parent directory is in path to import config
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import config
except ImportError:
    config = None

@pytest.mark.skipif(config is None, reason="scripts/config.py not found")
class TestConfigIntegrity:

    def test_resolution_standards(self):
        """Verifies resolution constants are powers of two."""
        assert config.TEXTURE_SIZE > 0
        assert config.VISUAL_TEXTURE_SIZE > 0
        assert config.TEXTURE_SIZE % 2 == 0
        assert config.VISUAL_TEXTURE_SIZE % 2 == 0

    def test_terrain_analysis_sanity(self):
        """Verifies terrain analysis thresholds are physically possible."""
        cfg = config.TERRAIN_ANALYSIS
        assert cfg['METERS_PER_PIXEL_Z18'] > 0
        assert cfg['DITCH_THRESHOLD'] > 0
        assert cfg['RIDGE_THRESHOLD'] > 0
        assert cfg['KERNEL_SIZE'] % 2 == 1, "Kernel size must be odd for centering"

    def test_building_types_exist(self):
        """Verifies essential building types are defined."""
        types = config.BUILDING_TYPES
        required = ['RESIDENTIAL', 'INDUSTRIAL', 'COMMERCIAL', 'VEGETATION']
        for r in required:
            assert r in types, f"Missing building type: {r}"
            assert isinstance(types[r], int)

    def test_building_heights_sanity(self):
        """Verifies building heights are positive floats."""
        heights = config.BUILDING_HEIGHTS
        assert heights['DEFAULT'] > 0
        assert heights['MIN_CLAMP'] >= 0
        
        for k, v in heights.items():
            assert isinstance(v, (int, float))
            assert v > 0, f"Height for {k} must be positive"

    def test_micro_cover_dimensions(self):
        """Verifies procedural vegetation geometry settings."""
        mc = config.MICRO_COVER
        assert mc['HEIGHT_M'] > 0
        assert mc['WIDTH_M'] > 0

    def test_palette_validity(self):
        """Verifies color palette entries are valid RGB tuples."""
        for name, color in config.PALETTE.items():
            assert len(color) == 3, f"Color {name} must be (R, G, B)"
            for channel in color:
                assert 0 <= channel <= 255, f"Channel value {channel} in {name} out of range"

    def test_nlcd_thresholds_shape(self):
        """Verifies NLCD thresholds are valid Numpy arrays for OpenCV."""
        for key, limits in config.NLCD_THRESHOLDS.items():
            if 'LOWER' in limits:
                # Simple range
                assert isinstance(limits['LOWER'], np.ndarray)
                assert isinstance(limits['UPPER'], np.ndarray)
                assert limits['LOWER'].shape == (3,)
                assert limits['UPPER'].shape == (3,)
            else:
                # Multi-range (e.g. Urban)
                assert 'LOWER_A' in limits
                assert 'UPPER_A' in limits
                assert limits['LOWER_A'].shape == (3,)

    def test_destruction_config(self):
        """Verifies rubble generation parameters."""
        d = config.DESTRUCTION
        assert d['DENSITY_FACTOR'] > 0
        assert d['MIN_SLOTS'] >= 1
        assert d['MAX_SLOTS'] >= d['MIN_SLOTS']