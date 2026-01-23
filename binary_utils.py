"""
@file scripts/binary_utils.py
@stamp 2025-12-29T13:20:00+08:00
@architectural-role Core Utility (Binary Serialization)
@description Shared library for enforcing the 'Universal Header' (Spec A2) and 
             ensuring byte-aligned, Little Endian serialization across the pipeline.
@core-principles
  1. UNIVERSAL HEADER: Enforces the 32-byte header schema for all binary assets.
  2. LITTLE ENDIAN: All binary assets must be Little Endian (<) for WebGL compatibility.
  3. TYPE SAFETY: Provides strict wrappers around struct.pack to prevent alignment errors.
@api-declaration
  - write_header(buffer, magic, version, type_id, count, payload_size)
  - read_header(buffer) -> tuple
  - pack_float32(value) -> bytes
  - pack_int32(value) -> bytes
  - pack_uint16(value) -> bytes
  - pack_string(value, length) -> bytes
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import struct
from typing import BinaryIO, Tuple

# --- CONSTANTS ---
# Spec A2: 32-byte Header
# <  : Little Endian
# 8s : Magic (8 bytes)
# H  : Version (2 bytes)
# H  : TypeID (2 bytes)
# I  : Count (4 bytes)
# I  : DataSize (4 bytes)
# 12x: Padding (12 bytes)
# Total: 8+2+2+4+4+12 = 32 bytes
HEADER_FORMAT = '<8sHHII12x'
HEADER_SIZE = 32

def write_header(
    buffer: BinaryIO, 
    magic: bytes, 
    version: int, 
    type_id: int, 
    count: int, 
    payload_size: int
) -> None:
    """
    Writes the standard 32-byte Grid Salvo binary header to the provided buffer.
    
    Args:
        buffer: A file-like object opened in binary write mode.
        magic: 8-byte identifier (e.g., b'GSALHMAP').
        version: Format version integer (uint16).
        type_id: Asset type identifier (uint16).
        count: Primary element count (uint32).
        payload_size: Total size of the data following the header (uint32).
    """
    # Ensure magic is exactly 8 bytes
    if len(magic) > 8:
        magic = magic[:8]
    
    header_bytes = struct.pack(
        HEADER_FORMAT,
        magic,
        version,
        type_id,
        count,
        payload_size
    )
    buffer.write(header_bytes)

def read_header(buffer: BinaryIO) -> Tuple[bytes, int, int, int, int]:
    """
    Reads and validates the 32-byte header from the buffer.
    
    Returns:
        tuple: (magic, version, type_id, count, payload_size)
    
    Raises:
        struct.error: If the buffer does not contain enough bytes.
    """
    data = buffer.read(HEADER_SIZE)
    if len(data) < HEADER_SIZE:
        raise struct.error("Buffer too small for header")
        
    unpacked = struct.unpack(HEADER_FORMAT, data)
    
    # Unpack tuple: (magic, ver, type, count, size)
    magic = unpacked[0].rstrip(b'\x00')
    version = unpacked[1]
    type_id = unpacked[2]
    count = unpacked[3]
    payload_size = unpacked[4]
    
    return magic, version, type_id, count, payload_size

def pack_float32(value: float) -> bytes:
    """Pack a single float32 (Little Endian)."""
    return struct.pack('<f', value)

def pack_int32(value: int) -> bytes:
    """Pack a single int32 (Little Endian)."""
    return struct.pack('<i', value)

def pack_uint16(value: int) -> bytes:
    """Pack a single uint16 (Little Endian)."""
    return struct.pack('<H', value)

def pack_string(value: str, length: int) -> bytes:
    """
    Packs a fixed-length string, padded with null bytes.
    
    Args:
        value: The string to encode.
        length: The fixed byte length of the output field.
    """
    encoded = value.encode('utf-8')
    return struct.pack(f'<{length}s', encoded)