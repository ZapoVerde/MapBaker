"""
@file scripts/validate_deployment.py
@stamp 2026-01-25T01:15:00Z
@architectural-role Quality Assurance (Remote)
@description Scans the remote R2 storage to verify the integrity of the deployment.
             Updated to correctly handle stripped magic bytes from binary_utils.
@core-principles
  1. LIGHTWEIGHT: Uses HTTP Range requests (bytes=0-31).
  2. SIZE INTEGRITY: Compares S3 Size vs Header Payload.
  3. COMPATIBILITY: Matches binary_utils null-stripping behavior.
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
    try:
        s3 = uploader.get_client()
    except Exception as e:
        print(f"❌ Failed to connect to R2: {e}")
        sys.exit(1)

    prefix = f"{tid}/bundles/composite/16/"
    print(f"🔍 Validating Remote Deployment: {prefix}")
    
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=config.R2_BUCKET_NAME, Prefix=prefix)
    
    total_objects = 0
    valid_bundles = 0
    corrupt_bundles = 0
    total_bytes = 0
    
    for page in pages:
        if 'Contents' not in page:
            continue
        
        for obj in page['Contents']:
            key = obj['Key']
            s3_size = obj['Size']
            
            if s3_size == 0: continue
            
            total_objects += 1
            total_bytes += s3_size

            try:
                # Range Request for Header
                response = s3.get_object(
                    Bucket=config.R2_BUCKET_NAME, 
                    Key=key, 
                    Range='bytes=0-31'
                )
                header_bytes = response['Body'].read()
                
                # read_header returns magic with nulls stripped
                magic, ver, type_id, count, payload_size = binary_utils.read_header(io.BytesIO(header_bytes))
                
                # Check Integrity
                is_valid = True
                
                # GSALPAK\x00 (8 bytes) is stripped to GSALPAK (7 bytes)
                if magic != b'GSALPAK': 
                    is_valid = False
                    clean_magic = magic.decode('utf-8', errors='ignore')
                    print(f"   ❌ [BAD MAGIC] {key}: Got '{clean_magic}'")
                
                if s3_size != (32 + payload_size): 
                    is_valid = False
                    print(f"   ⚠️  [CORRUPT]   {key}: Size mismatch")
                
                if is_valid:
                    valid_bundles += 1
                else:
                    corrupt_bundles += 1
                    
                if total_objects % 500 == 0:
                    print(f"   ... Scanned {total_objects} bundles ...")
                    
            except Exception as e:
                print(f"   ❌ [ERROR]     {key}: {e}")
                corrupt_bundles += 1

    print("\n" + "="*60)
    print(f"DEPLOYMENT SUMMARY: {tid}")
    print("="*60)
    print(f"   Total Bundles:   {total_objects}")
    print(f"   Total Size:      {total_bytes / (1024*1024):.2f} MB")
    print(f"   Average Bundle:  {(total_bytes / total_objects) / 1024:.1f} KB" if total_objects > 0 else "   N/A")
    print("-" * 60)
    print(f"   ✅ Healthy:      {valid_bundles}")
    print(f"   ❌ Corrupt:      {corrupt_bundles}")
    print("="*60)
    
    if corrupt_bundles > 0:
        sys.exit(1)
    
    if total_objects == 0:
        print("⚠️  Warning: No bundles found in path!")
        sys.exit(1)

    print("✨ Integrity Audit Passed.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("id")
    args = parser.parse_args()
    validate_remote(args.id)