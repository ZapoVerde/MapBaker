"""
@file scripts/validate_deployment.py
@stamp 2026-01-25T00:00:00Z
@architectural-role Quality Assurance (Remote)
@description Scans the remote R2 storage to verify the integrity of the deployment.
             Performs lightweight Header checks (Range Requests) to validate
             Magic bytes and File Size consistency without downloading full assets.
@core-principles
  1. LIGHTWEIGHT: Uses HTTP Range requests (bytes=0-31) to avoid bandwidth costs.
  2. SIZE INTEGRITY: Compares S3 Object Size vs Header Payload Size to detect truncated uploads.
  3. ZERO TOLERANCE: Any corrupted file triggers a non-zero exit code.
@contract
  assertions:
    purity: stateful
    state_ownership: [r2_connection]
    external_io: [https_get, stdout]
"""

import argparse
import sys
import os
import io

# Ensure pipeline imports
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import uploader
import config
import binary_utils

def validate_remote(tid):
    """
    Scans R2 for all bundles in a theatre and verifies their headers.
    """
    try:
        s3 = uploader.get_client()
    except Exception as e:
        print(f"❌ Failed to connect to R2: {e}")
        sys.exit(1)

    prefix = f"{tid}/bundles/composite/16/"
    print(f"🔍 Validating Remote Deployment: {prefix}")
    print(f"   Bucket: {config.R2_BUCKET_NAME}")
    
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=config.R2_BUCKET_NAME, Prefix=prefix)
    
    total = 0
    valid = 0
    invalid = 0
    
    for page in pages:
        if 'Contents' not in page:
            continue
        
        for obj in page['Contents']:
            total += 1
            key = obj['Key']
            s3_size = obj['Size']
            
            # Skip folders or zero-byte placeholders
            if s3_size == 0:
                continue

            try:
                # 1. Fetch Header (First 32 bytes)
                response = s3.get_object(
                    Bucket=config.R2_BUCKET_NAME, 
                    Key=key, 
                    Range='bytes=0-31'
                )
                header_bytes = response['Body'].read()
                
                # 2. Check Magic & Structure
                if len(header_bytes) < 32:
                    print(f"   ❌ [TRUNCATED] {key}: Header incomplete ({len(header_bytes)} bytes)")
                    invalid += 1
                    continue
                    
                # Parse using authoritative library
                magic, ver, type_id, count, payload_size = binary_utils.read_header(io.BytesIO(header_bytes))
                
                # 3. Check Magic
                if magic != b'GSALPAK\x00':
                    clean_magic = magic.decode('utf-8', errors='ignore')
                    print(f"   ❌ [BAD MAGIC] {key}: Expected GSALPAK, got '{clean_magic}'")
                    invalid += 1
                    continue
                
                # 4. Check Size Consistency
                # The file on disk MUST equal Header(32) + Payload Size
                expected_size = 32 + payload_size
                
                if s3_size != expected_size:
                    print(f"   ⚠️  [CORRUPT]   {key}: S3 Size ({s3_size}) != Header Claim ({expected_size})")
                    invalid += 1
                    continue
                    
                valid += 1
                if total % 500 == 0:
                    print(f"   ... Verified {total} bundles ...")
                    
            except Exception as e:
                print(f"   ❌ [ERROR]     {key}: {e}")
                invalid += 1

    print("-" * 60)
    print(f"Deployment Report for '{tid}':")
    print(f"   Total Objects: {total}")
    print(f"   ✅ Integrity OK: {valid}")
    print(f"   ❌ Corrupt/Fail: {invalid}")
    
    if invalid > 0:
        print(f"🚨 VALIDATION FAILED. {invalid} corrupt files detected.")
        sys.exit(1)
    else:
        print("✨ All checks passed. Deployment is healthy.")
        sys.exit(0)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Grid Salvo Remote Validator")
    parser.add_argument("id", help="Theatre ID (e.g. krasnovia_gap)")
    args = parser.parse_args()
    
    validate_remote(args.id)