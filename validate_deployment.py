"""
@file scripts/validate_deployment.py
@stamp 2026-01-25T02:00:00Z
@architectural-role Quality Assurance (Remote)
@description Scans the remote R2 storage to verify the integrity of the deployment.
             Uses ThreadPoolExecutor to perform parallel HEAD/Range requests, 
             drastically reducing latency for large datasets.
@core-principles
  1. PARALLELISM: Uses worker threads to overcome serial network latency (10x speedup).
  2. SIZE INTEGRITY: Compares S3 Size vs Header Payload.
  3. COMPATIBILITY: Matches binary_utils null-stripping behavior.
@contract
  assertions:
    purity: stateful
    state_ownership: [r2_connection]
    external_io: [https_apis, stdout]
"""

import argparse
import sys
import os
import io
import time
import concurrent.futures
import threading

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import uploader
import config
import binary_utils

# Thread-safe counters
_stats_lock = threading.Lock()
_valid_bundles = 0
_corrupt_bundles = 0
_total_scanned = 0

def validate_worker(s3, bucket, key, s3_size):
    """
    Worker function to validate a single bundle.
    Returns: (is_valid, size_bytes, error_msg)
    """
    try:
        # Range Request for Header (First 32 bytes)
        response = s3.get_object(
            Bucket=bucket, 
            Key=key, 
            Range='bytes=0-31'
        )
        header_bytes = response['Body'].read()
        
        # read_header returns magic with nulls stripped
        magic, ver, type_id, count, payload_size = binary_utils.read_header(io.BytesIO(header_bytes))
        
        # Check Integrity
        
        # GSALPAK\x00 (8 bytes) is stripped to GSALPAK (7 bytes)
        if magic != b'GSALPAK': 
            clean_magic = magic.decode('utf-8', errors='ignore')
            return (False, s3_size, f"BAD MAGIC: Got '{clean_magic}'")
        
        # Total size = Header (32) + Payload
        expected_size = 32 + payload_size
        if s3_size != expected_size: 
            return (False, s3_size, f"SIZE MISMATCH: Header says {expected_size}, S3 says {s3_size}")
        
        return (True, s3_size, None)
            
    except Exception as e:
        return (False, s3_size, str(e))

def validate_remote(tid):
    global _valid_bundles, _corrupt_bundles, _total_scanned
    
    try:
        s3 = uploader.get_client()
    except Exception as e:
        print(f"❌ Failed to connect to R2: {e}")
        sys.exit(1)

    prefix = f"{tid}/bundles/composite/16/"
    print(f"🔍 Validating Remote Deployment: {prefix}")
    print("   Fetching file list (this may take a moment)...")
    
    # 1. Fetch List First (Fast)
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=config.R2_BUCKET_NAME, Prefix=prefix)
    
    tasks = []
    
    for page in pages:
        if 'Contents' not in page:
            continue
        for obj in page['Contents']:
            tasks.append({
                'key': obj['Key'],
                'size': obj['Size']
            })
            
    total_objects = len(tasks)
    if total_objects == 0:
        print("⚠️  Warning: No bundles found in path!")
        sys.exit(1)
        
    print(f"   Found {total_objects} bundles. Starting parallel validation (20 threads)...")
    
    start_time = time.time()
    total_bytes = 0
    
    # 2. Parallel Execution
    # Boto3 clients are thread-safe, so we pass the same client instance to workers.
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
        # Map tasks to futures
        future_to_key = {
            executor.submit(validate_worker, s3, config.R2_BUCKET_NAME, t['key'], t['size']): t['key'] 
            for t in tasks
        }
        
        for future in concurrent.futures.as_completed(future_to_key):
            key = future_to_key[future]
            try:
                is_valid, size, error_msg = future.result()
                
                with _stats_lock:
                    _total_scanned += 1
                    total_bytes += size
                    if is_valid:
                        _valid_bundles += 1
                    else:
                        _corrupt_bundles += 1
                        print(f"   ❌ {key}: {error_msg}")
                    
                    if _total_scanned % 100 == 0:
                        # Simple progress update
                        elapsed = time.time() - start_time
                        if elapsed > 0:
                            rate = _total_scanned / elapsed
                            print(f"   ... {_total_scanned}/{total_objects} ({(_total_scanned/total_objects)*100:.1f}%) - {rate:.1f} files/sec")
                        
            except Exception as exc:
                print(f"   ❌ FATAL ERROR processing {key}: {exc}")
                with _stats_lock:
                    _corrupt_bundles += 1

    duration = time.time() - start_time

    print("\n" + "="*60)
    print(f"DEPLOYMENT SUMMARY: {tid}")
    print("="*60)
    print(f"   Total Bundles:   {_total_scanned}")
    print(f"   Total Size:      {total_bytes / (1024*1024):.2f} MB")
    print(f"   Time Taken:      {duration:.2f}s")
    print("-" * 60)
    print(f"   ✅ Healthy:      {_valid_bundles}")
    print(f"   ❌ Corrupt:      {_corrupt_bundles}")
    print("="*60)
    
    if _corrupt_bundles > 0:
        sys.exit(1)

    print("✨ Integrity Audit Passed.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("id")
    args = parser.parse_args()
    validate_remote(args.id)