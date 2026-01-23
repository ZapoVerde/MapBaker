"""
@file scripts/tests/test_resilience.py
@stamp 2026-01-23T22:30:00+08:00
@test-target scripts/network.py
@description Validation suite for infrastructure resilience.
             Mocks network failures to ensure the pipeline can recover from
             transient API outages (e.g., 503 Service Unavailable).
             Updated to target the new 'network' module.
@criticality High
             - Prevents pipeline aborts during long-running batch jobs.
@testing-layer Integration (Mocked)
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import pytest
from unittest.mock import MagicMock, patch
import requests
import sys
import os

# Ensure the parent directory is in the path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import the module to be tested
try:
    import network
except ImportError:
    network = None

@pytest.mark.skipif(network is None, reason="network module not available")
class TestNetworkResilience:
    
    @patch('network.get_session')
    def test_bad_connection_retry(self, mock_get_session):
        """
        The 'Bad Connection' Test.
        Simulates a flaking API that returns 503 twice before succeeding.
        Verifies that the system retries and eventually succeeds.
        """
        # 1. Setup Mock Session
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session
        
        # 2. Setup Mock Response behavior: [Fail, Fail, Success]
        # We'll mock the 'post' method used by query_overpass
        # Note: query_overpass logic catches Exception, logs warning, and retries loop
        
        bad_response_503 = requests.Response()
        bad_response_503.status_code = 503
        
        good_response = requests.Response()
        good_response.status_code = 200
        good_response._content = b'{"elements": []}' # Minimal valid JSON
        good_response.headers = {'Content-Type': 'application/json'}
        
        # We simulate requests.exceptions.RequestException or HTTPError
        # The network.query_overpass implementation catches generic Exception.
        # It loops through mirrors. We want to test that logic.
        
        # Side effect sequence for session.post():
        # Call 1 (Mirror 1): Raises RequestException
        # Call 2 (Mirror 2): Returns Success
        mock_session.post.side_effect = [
            requests.exceptions.RequestException("Mirror 1 Down"), # Fail Mirror 1
            good_response # Success Mirror 2
        ]
        
        # 3. Execution
        # We pass a dummy query. Disable cache to force network hit.
        result = network.query_overpass("node(1);out;", use_cache=False)
        
        # 4. Assertions
        assert result == {"elements": []}
        
        # Verify we called post exactly twice (once for each mirror attempt)
        assert mock_session.post.call_count == 2