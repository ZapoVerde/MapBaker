"""
@file scripts/tests/test_topology.py
@stamp 2026-01-24T16:15:00Z
@test-target scripts/foundation/visuals_topology.py
@description Unit tests for the Vector Topology engine.
             Verifies that coastline gaps are correctly bridged by manual rules
             and that dangling ends near the map edge are automatically snapped
             to prevent 'Infinite Ocean' flood-fill leaks.
@criticality High
             1. Render Safety: If coastlines leak, the entire map renders as underwater.
             2. Data Integrity: Verifies stable ID generation for manifest overrides.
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

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from foundation import visuals_topology as topo
except ImportError:
    topo = None

@pytest.mark.skipif(topo is None, reason="Foundation modules not available")
class TestTopologyLogic:

    def test_endpoint_id_stability(self):
        """
        Verifies that endpoint IDs are deterministic based on coordinate and bearing.
        This is crucial because manual overrides in 'manifest.json' rely on these IDs.
        """
        # Point at 100, 100 facing East (90 deg)
        # ID format: X_Z_Direction
        pt = (100.5, 100.5) # Should truncate to int
        bearing = 90.0 # East
        
        uid = topo.generate_endpoint_id(pt, bearing)
        
        assert uid == "100_100_E", f"Unexpected ID format: {uid}"

        # Test Cardinal Directions
        assert topo.generate_endpoint_id((0,0), 0.0) == "0_0_N"
        assert topo.generate_endpoint_id((0,0), 180.0) == "0_0_S"
        assert topo.generate_endpoint_id((0,0), 270.0) == "0_0_W"

    def test_manual_bridge_closure(self):
        """
        Verifies that a 'bridge' rule correctly connects two specific endpoints.
        """
        theatre_size = 1000.0
        
        # Line A: 0,0 -> 10,0 (Ends at 10,0 facing East)
        # Line B: 20,0 -> 30,0 (Starts at 20,0 facing East)
        lines = [
            [(0,0), (10,0)],
            [(20,0), (30,0)]
        ]
        
        # ID Generation Logic: Vector pointing OUT of the line.
        # Line A End (10,0): Vector from (0,0) to (10,0) is East. ID: '10_0_E'.
        # Line B Start (20,0): Vector from (30,0) to (20,0) is West. ID: '20_0_W'.
        
        overrides = [{
            'type': 'bridge',
            'from': '10_0_E',
            'to': '20_0_W' # Corrected from '20_0_E'
        }]
        
        closures, debug_pts = topo.process_linear_topology(lines, overrides, theatre_size)
        
        # Expect one closure segment: (10,0) -> (20,0)
        assert len(closures) == 1
        start, end = closures[0]
        assert start == (10, 0)
        assert end == (20, 0)
        
        # Check statuses
        dangling_count = 0
        closed_count = 0
        for dp in debug_pts:
            if dp['status'] == 'dangling': dangling_count += 1
            if dp['status'] == 'closed': closed_count += 1
            
        # Line A Start (0,0) -> Dangling
        # Line A End (10,0) -> Closed
        # Line B Start (20,0) -> Closed
        # Line B End (30,0) -> Dangling
        assert closed_count == 2
        assert dangling_count == 2

    def test_viewport_snap_logic(self):
        """
        Verifies that the `close_coastlines` wrapper automatically snaps
        dangling ends to the nearest viewport edge if within threshold.
        """
        theatre_size = 1000.0
        half = 500.0
        
        # Viewport bounds: -500 to 500.
        # Threshold (VIEWPORT_SNAP) is 250m.
        
        # Line ending at (0, 400). 
        # South Edge is at Z=500. Distance = 100m.
        # Should snap South.
        lines = [
            [(0, 0), (0, 400)]
        ]
        
        # Empty manifest overrides
        manifest = {'coastline_overrides': []}
        
        closures, report, _ = topo.close_coastlines(manifest, lines, theatre_size)
        
        assert len(closures) == 1
        start, end = closures[0]
        
        assert start == (0, 400)
        # End should be South Edge + Overshoot (5000)
        # Z = 500 + 5000 = 5500
        assert end[1] == 5500.0 
        assert end[0] == 0.0 # X should remain 0
        
        assert len(report['viewport_snaps']) == 1

    def test_viewport_snap_ignore_center(self):
        """
        Verifies that a dangling line in the center of the map is NOT snapped.
        """
        theatre_size = 2000.0 # Huge map
        # Line ending at 0,0. Edges are at +/- 1000.
        # Distance 1000 > 250.
        lines = [
            [(-10, 0), (0, 0)]
        ]
        
        manifest = {'coastline_overrides': []}
        
        closures, _, _ = topo.close_coastlines(manifest, lines, theatre_size)
        
        # Should remain open (dangling)
        assert len(closures) == 0