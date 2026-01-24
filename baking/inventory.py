"""
@file scripts/baking/inventory.py
@stamp 2026-01-24T11:20:00Z
@architectural-role Infrastructure (State Awareness)
@description Manages the "Remote State" of the build. 
             Queries Cloudflare R2 to generate a manifest of existing bundles,
             enabling the pipeline to skip redundant processing.
@core-principles
  1. FAIL-SAFE: If the network fails, return an empty set (force rebuild) rather than crashing.
  2. READ-ONLY: This module only lists objects; it never deletes or modifies them.
  3. SET-BASED: Returns a Python set for O(1) existence checks during the bake loop.
@api-declaration
  - get_remote_bundle_list(tid) -> set[str]
@contract
  assertions:
    purity: stateful
    state_ownership: [r2_bucket]
    external_io: [https_apis, aws_s3]
"""

import logging
import os
import sys

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import uploader
import config

logger = logging.getLogger("GridSalvo")

def get_remote_bundle_list(tid):
    """
    Fetches the list of existing Z16 Composite Bundles from R2.
    Used for stateless CI/CD builds to prevent re-baking existing tiles.
    
    Args:
        tid (str): Theatre ID (e.g. 'krasnovia_gap')
        
    Returns:
        set: A set of filenames (e.g. {'40_40.pak', '41_40.pak'})
    """
    logger.info(f"☁️  Checking Cloud Inventory for '{tid}'...")
    
    try:
        s3 = uploader.get_client()
        paginator = s3.get_paginator('list_objects_v2')
        
        # Target Path: {tid}/bundles/composite/16/
        prefix = f"{tid}/bundles/composite/16/"
        
        existing = set()
        count = 0
        
        for page in paginator.paginate(Bucket=config.R2_BUCKET_NAME, Prefix=prefix):
            if 'Contents' in page:
                for obj in page['Contents']:
                    # Extract filename: "krasnovia_gap/bundles/composite/16/40_40.pak" -> "40_40.pak"
                    key = obj['Key']
                    filename = os.path.basename(key)
                    existing.add(filename)
                    count += 1
                    
        logger.info(f"   ✅ Found {count} existing bundles on R2.")
        return existing
        
    except Exception as e:
        logger.warning(f"   ⚠️  Failed to fetch remote inventory: {e}")
        logger.warning("      Proceeding as if cloud is empty (Full Rebuild).")
        return set()