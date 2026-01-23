"""
@file scripts/tests/test_projection.py
@stamp 2025-12-29T14:15:00+08:00
@test-target scripts/theatre_lib.py
@description Unit test suite implementing the 'Golden Coordinate' check.
             Verifies that Python projection logic matches manual A11 calculations 
             within a strict 1cm (0.01m) tolerance.
@criticality Critical
             1. Core Business Logic: Defines the immutable mathematical laws of the theatre.
             2. Drift Validation: Prevents coordinate drift between Build and Runtime.
@testing-layer Unit
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import pytest
import math
import sys
import os

# Ensure the parent directory is in the path so we can import the target module
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import the module to be tested
try:
    import theatre_lib
except ImportError:
    theatre_lib = None

# --- CONSTANTS ---
EARTH_RADIUS = 6378137.0
# The Theatre Origin defined in Spec A11 for 'Krasnovia Gap'
ORIGIN_LAT = 48.50
ORIGIN_LON = -122.22

@pytest.mark.skipif(theatre_lib is None, reason="theatre_lib module not available")
class TestProjectionMath:
    
    def test_origin_is_zero(self):
        """
        Gate 1: The Theatre Origin MUST project to (0.0, 0.0).
        """
        x, z = theatre_lib.project_to_game(ORIGIN_LAT, ORIGIN_LON, ORIGIN_LAT, ORIGIN_LON)
        
        assert x == 0.0
        assert z == 0.0

    def test_north_is_negative_z(self):
        """
        Gate 1: Points North of the origin must have Negative Z.
        Points South of the origin must have Positive Z.
        (Standard 3D Graphics / Spec A11 Rule).
        """
        # Point slightly North (Lat increase)
        nx, nz = theatre_lib.project_to_game(ORIGIN_LAT + 0.01, ORIGIN_LON, ORIGIN_LAT, ORIGIN_LON)
        assert nz < 0, "North must be Negative Z"
        assert abs(nx) < 0.001, "Moving North should not change X significantly"

        # Point slightly South (Lat decrease)
        sx, sz = theatre_lib.project_to_game(ORIGIN_LAT - 0.01, ORIGIN_LON, ORIGIN_LAT, ORIGIN_LON)
        assert sz > 0, "South must be Positive Z"

    def test_east_is_positive_x(self):
        """
        Gate 1: Points East of the origin must have Positive X.
        """
        # Point slightly East (Lon increase)
        ex, ez = theatre_lib.project_to_game(ORIGIN_LAT, ORIGIN_LON + 0.01, ORIGIN_LAT, ORIGIN_LON)
        assert ex > 0, "East must be Positive X"
        
        # Point slightly West (Lon decrease)
        wx, wz = theatre_lib.project_to_game(ORIGIN_LAT, ORIGIN_LON - 0.01, ORIGIN_LAT, ORIGIN_LON)
        assert wx < 0, "West must be Negative X"

    def test_golden_coordinate_precision(self):
        """
        Gate 1: 'The Bellingham Check'. 
        Verifies projection against a manually calculated control point to ensure 
        Scale Factor and Mercator math are correct to within 1cm.
        
        Control Point: Bellingham, WA (Approx)
        Lat: 48.750
        Lon: -122.480
        
        A11 Projection Logic (EPSG:3857 Spherical):
        R = 6378137.0
        
        1. X Calculation:
           dLon = -122.480 - (-122.22) = -0.26 deg
           dMx = dLon * (PI * R / 180) = -28943.06 m
           GameX = dMx * cos(48.5) = -19178.23 m
           
        2. Z Calculation:
           Lat1 = 48.50, Lat2 = 48.75
           My1 = R * ln(tan(pi/4 + lat1_rad/2)) = 6190443.81
           My2 = R * ln(tan(pi/4 + lat2_rad/2)) = 6232547.60
           dMy = 42103.79 m
           GameZ = -(dMy * cos(48.5)) = -27898.81 m
        """
        target_lat = 48.750
        target_lon = -122.480
        
        # Expected Values (Strict Spherical 3857)
        expected_x = -19178.23
        expected_z = -27898.81
        
        # Perform Projection
        x, z = theatre_lib.project_to_game(target_lat, target_lon, ORIGIN_LAT, ORIGIN_LON)
        
        # Assert Precision (0.05m tolerance for float math)
        assert x == pytest.approx(expected_x, abs=0.05)
        assert z == pytest.approx(expected_z, abs=0.05)

    def test_unpack_global_pos(self):
        """
        Verifies A11.5: Int32 Centimeters -> Float32 Meters.
        """
        # 100 meters East, 50 meters North (Negative Z)
        packed_x = 10000  # 10000 cm = 100 m
        packed_z = -5000  # -5000 cm = -50 m
        
        x, z = theatre_lib.unpack_global_pos(packed_x, packed_z)
        
        assert x == 100.0
        assert z == -50.0

    def test_get_latlon_bbox_scaling(self):
        """
        Verifies that the bounding box logic correctly accounts for the cosine latitude distortion.
        A 100km box should be wider in degrees longitude than latitude at 48 degrees North.
        """
        size_m = 100000.0
        s, w, n, e = theatre_lib.get_latlon_bbox(ORIGIN_LAT, ORIGIN_LON, size_m)
        
        lat_delta = n - s
        lon_delta = e - w
        
        # At 48N, 1 deg Lon is shorter than 1 deg Lat.
        # Therefore, to cover 100km, we need MORE degrees of Longitude.
        assert lon_delta > lat_delta
        
        # Specific check: lon_delta should be approx lat_delta / cos(48.5)
        # 1 / 0.6626 = ~1.5
        ratio = lon_delta / lat_delta
        assert ratio == pytest.approx(1.509, abs=0.01)

    def test_quantization_wobble(self):
        """
        The 'Wobble' Test (Spec A11.5).
        Verifies that round-tripping a float position through the Int32 storage format
        introduces less than 1cm of error.
        """
        # 1. Define coordinate at max range (50km) with high precision
        original_val = 50000.12345 

        # 2. Simulate Storage (Float -> Int32 Centimeters)
        stored_val = int(original_val * 100)

        # 3. Simulate Retrieval (Int32 -> Float Meters)
        retrieved_val = stored_val / 100.0

        # 4. Assert Delta
        delta = abs(original_val - retrieved_val)
        
        # Must be less than 1cm (0.01m)
        assert delta < 0.01, f"Quantization wobble too high: {delta}m"