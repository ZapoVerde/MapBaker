"""
@file scripts/tests/test_workload.py
@stamp 2026-01-24T18:15:00Z
@test-target scripts/baking/workload.py
@description Unit tests for the Refactored Workload Scheduler.
             Verifies the 'Composable Scope' logic: ensuring that Scope (Center/Full)
             and Distribution (Sharding) apply correctly in sequence.
@criticality High
             1. CI/CD Efficiency: Ensures the 'Golden Swarm' strategy actually distributes work.
             2. Completeness: Verifies that no tiles are dropped when sharding is active.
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
    from baking import workload
except ImportError:
    workload = None

# Mock Args object for testing CLI inputs
class MockArgs:
    def __init__(self, sector=None, mega_sector=None, center_matrix=None, shard_id=None, shard_count=None):
        self.sector = sector
        self.mega_sector = mega_sector
        self.center_matrix = center_matrix
        self.shard_id = shard_id
        self.shard_count = shard_count

@pytest.mark.skipif(workload is None, reason="Baking modules not available")
class TestWorkloadDistribution:

    def test_golden_swarm_distribution(self):
        """
        The 'Golden Swarm' Verification.
        Scenario: User requests 'center' sector (16 tiles) with 16 workers.
        Expectation: Each worker gets exactly 1 tile. No duplicates.
        """
        GRID_SIZE = 84
        workers = 16
        
        assigned_tiles = set()
        
        for i in range(workers):
            args = MockArgs(sector="center", shard_id=i, shard_count=workers)
            queue = workload.calculate_work_queue(args, GRID_SIZE)
            
            # Assert exact assignment
            assert len(queue) == 1, f"Worker {i} should have 1 tile, got {len(queue)}"
            
            tile = queue[0]
            assert tile not in assigned_tiles, f"Tile {tile} assigned twice!"
            assigned_tiles.add(tile)
            
        # Assert completeness (4x4 = 16 tiles)
        assert len(assigned_tiles) == 16

    def test_production_sharding(self):
        """
        The 'Card Dealer' Verification.
        Scenario: Full grid (84x84 = 7056 tiles), 20 workers.
        Expectation: Tiles distributed evenly via modulo arithmetic.
        """
        GRID_SIZE = 84
        TOTAL_TILES = 84 * 84
        WORKERS = 20
        
        total_assigned = 0
        
        for i in range(WORKERS):
            args = MockArgs(sector="full", shard_id=i, shard_count=WORKERS)
            queue = workload.calculate_work_queue(args, GRID_SIZE)
            
            # Rough check: 7056 / 20 = 352.8. Should be 352 or 353.
            assert 350 < len(queue) < 355
            total_assigned += len(queue)
            
        assert total_assigned == TOTAL_TILES, "Some tiles were left behind!"

    def test_single_tile_sharding(self):
        """
        Edge Case: Explicit single tile request with multiple workers.
        Only one worker should pick it up.
        """
        GRID_SIZE = 84
        target = "42_42"
        workers = 5
        
        active_workers = 0
        
        for i in range(workers):
            args = MockArgs(sector=target, shard_id=i, shard_count=workers)
            queue = workload.calculate_work_queue(args, GRID_SIZE)
            
            if len(queue) > 0:
                active_workers += 1
                assert len(queue) == 1
                assert queue[0] == (42, 42)
        
        assert active_workers == 1, "Only one worker should have processed the single task"

    def test_legacy_mega_sector_scope(self):
        """
        Verifies that legacy args still define scope correctly before sharding.
        """
        GRID_SIZE = 84
        # Mega Sector 0_0 is 17x17 = 289 tiles
        args = MockArgs(mega_sector="0_0") # No sharding
        queue = workload.calculate_work_queue(args, GRID_SIZE)
        
        assert len(queue) == 289
        assert (0,0) in queue
        assert (16,16) in queue

    def test_shard_validation(self):
        """
        Verifies bounds checking on shard arguments.
        """
        GRID_SIZE = 84
        
        # ID out of range
        args_bad = MockArgs(sector="full", shard_id=5, shard_count=5) # IDs are 0-4
        queue = workload.calculate_work_queue(args_bad, GRID_SIZE)
        assert len(queue) == 0
        
        # Missing count
        args_missing = MockArgs(sector="full", shard_id=0)
        queue = workload.calculate_work_queue(args_missing, GRID_SIZE)
        assert len(queue) == 0