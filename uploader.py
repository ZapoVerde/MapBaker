"""
@file scripts/uploader.py
@stamp 2025-12-21T21:15:00Z
@architectural-role Utility
@description Centralized R2 Storage Uploader. Handles S3 client initialization, content-type detection, and threaded upload tasks.
@core-principles
1. ABSTRACTION: Hides Boto3 complexity and R2 connection details.
2. UTILITY: Provides both synchronous and thread-safe worker methods for uploads.
3. CLEANUP: Supports "Streaming Mode" (delete local after upload) for disk-constrained environments.
@contract
  assertions:
    purity: stateful
    state_ownership: [r2_connection, global_counter]
    external_io: [https_put, file_read, file_delete]
"""

import os
import sys
import threading
import config 

# Try to import boto3
try:
    import boto3
    from botocore.exceptions import NoCredentialsError
    BOTO_AVAILABLE = True
except ImportError:
    BOTO_AVAILABLE = False

# --- Configuration ---
R2_BUCKET_NAME = config.R2_BUCKET_NAME 

# Thread-safe counter for batch operations
_upload_counter = 0
_upload_lock = threading.Lock()

def get_client():
    """
    Initializes and returns a Boto3 S3 client for Cloudflare R2.
    Exits the process if credentials or dependencies are missing.
    """
    if not BOTO_AVAILABLE:
        print("❌ Error: 'boto3' module not found. Run 'pip install boto3'")
        sys.exit(1)
        
    account_id = os.environ.get("R2_ACCOUNT_ID")
    access_key = os.environ.get("R2_ACCESS_KEY_ID")
    secret_key = os.environ.get("R2_SECRET_ACCESS_KEY")
    
    if not account_id or not access_key or not secret_key:
        print("❌ Error: Missing R2 environment variables (R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY)")
        sys.exit(1)

    return boto3.client(
        's3',
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto"
    )

def _get_content_type(path):
    if path.endswith(".png"): return "image/png"
    if path.endswith(".jpg") or path.endswith(".jpeg"): return "image/jpeg"
    if path.endswith(".bin"): return "application/octet-stream"
    if path.endswith(".json"): return "application/json"
    return "application/octet-stream"

def upload_file_sync(client, local_path, object_key, delete_after=False):
    """
    Synchronous upload of a single file.
    """
    if not os.path.exists(local_path):
        print(f"⚠️  Skipping Upload (File missing): {local_path}")
        return False

    try:
        content_type = _get_content_type(local_path)
        
        client.upload_file(
            local_path, 
            R2_BUCKET_NAME, 
            object_key,
            ExtraArgs={'ContentType': content_type}
        )
        
        if delete_after:
            os.remove(local_path)
            
        return True
    except Exception as e:
        print(f"❌ Upload Failed ({object_key}): {e}")
        return False

def upload_task(client, local_path, object_key, delete_after=False):
    """
    Worker function designed for ThreadPoolExecutor. 
    Handles upload, cleanup, and thread-safe progress logging.
    """
    global _upload_counter
    
    success = upload_file_sync(client, local_path, object_key, delete_after)
    
    if success:
        with _upload_lock:
            _upload_counter += 1            
    
    return success

def reset_counter():
    """Resets the global upload counter for a new batch."""
    global _upload_counter
    with _upload_lock:
        _upload_counter = 0

def get_remote_manifest(s3_client, theatre_id):
    """
    Returns a Set of all keys currently existing in R2 for this theatre.
    Used by CI/CD to prevent re-baking existing tiles on a fresh runner.
    """
    print(f"☁️  Fetching remote inventory for '{theatre_id}'...")
    paginator = s3_client.get_paginator('list_objects_v2')
    prefix = f"{theatre_id}/tiles/topo/"
    
    existing_keys = set()
    try:
        for page in paginator.paginate(Bucket=config.R2_BUCKET_NAME, Prefix=prefix):
            if 'Contents' in page:
                for obj in page['Contents']:
                    existing_keys.add(obj['Key'])
        print(f"   ✅ Found {len(existing_keys)} existing tiles on R2.")
        return existing_keys
    except Exception as e:
        print(f"   ⚠️  Could not fetch remote inventory: {e}")
        return set()