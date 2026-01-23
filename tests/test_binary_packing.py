"""
@file scripts/tests/test_binary_packing.py
@stamp 2025-12-29T13:10:00+08:00
@test-target scripts/binary_utils.py
@description Unit test suite verifying the round-trip integrity of binary structures 
             and the byte-exact correctness of the Universal Header (Spec A2).
@criticality Critical
             1. Core Domain Model Definition: Defines the binary structure for all runtime assets.
             2. Alignment errors here cause runtime crashes in the WebGL client.
@testing-layer Unit
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: none
"""

import struct
import io
import pytest
import sys
import os

# Ensure the parent directory is in the path so we can import the target module
# (This simulates running from the 'scripts/' root)
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Attempt to import the module-to-be-tested. 
# This will fail initially (Red Phase of TDD), which is expected.
try:
    import binary_utils
except ImportError:
    binary_utils = None


@pytest.mark.skipif(binary_utils is None, reason="binary_utils module not yet implemented (TDD Red Phase)")
class TestBinaryPacking:
    
    def test_header_magic_and_size(self):
        """
        Verifies that the written header is exactly 32 bytes and starts with the correct Magic.
        """
        buffer = io.BytesIO()
        magic = b'TESTMAGIC'[:8] # Ensure 8 bytes
        version = 1
        type_id = 42
        count = 100
        payload_size = 1024

        binary_utils.write_header(buffer, magic, version, type_id, count, payload_size)
        
        data = buffer.getvalue()
        
        # Assertion 1: Exact Size (A2 Spec Requirement)
        assert len(data) == 32, f"Header must be 32 bytes, got {len(data)}"
        
        # Assertion 2: Magic Alignment
        # The first 8 bytes must match the magic, padded with nulls if short
        unpacked_magic = struct.unpack('<8s', data[:8])[0]
        assert unpacked_magic.rstrip(b'\x00') == magic.rstrip(b'\x00')

    def test_header_round_trip(self):
        """
        Verifies that data written to the header can be read back exactly.
        """
        buffer = io.BytesIO()
        magic = b'GSALTEST'
        version = 2
        type_id = 128
        count = 5000
        payload_size = 65536

        # Write
        binary_utils.write_header(buffer, magic, version, type_id, count, payload_size)
        
        # Rewind and Read
        buffer.seek(0)
        read_magic, read_ver, read_type, read_count, read_size = binary_utils.read_header(buffer)

        assert read_magic == magic
        assert read_ver == version
        assert read_type == type_id
        assert read_count == count
        assert read_size == payload_size

    def test_header_padding_is_zeroed(self):
        """
        Verifies that the 12 bytes of padding in the header are zeroed out.
        """
        buffer = io.BytesIO()
        binary_utils.write_header(buffer, b'TEST', 1, 1, 1, 1)
        
        data = buffer.getvalue()
        
        # Padding is the last 12 bytes
        padding = data[20:]
        assert len(padding) == 12
        assert padding == b'\x00' * 12

    def test_primitive_packing(self):
        """
        Verifies strictly typed packing methods for Primitives.
        Ensures Little Endian ('<') usage.
        """
        # Test Float32
        val_f = 123.456
        packed_f = binary_utils.pack_float32(val_f)
        assert len(packed_f) == 4
        unpacked_f = struct.unpack('<f', packed_f)[0]
        assert abs(unpacked_f - val_f) < 0.0001

        # Test Int32
        val_i = -999999
        packed_i = binary_utils.pack_int32(val_i)
        assert len(packed_i) == 4
        unpacked_i = struct.unpack('<i', packed_i)[0]
        assert unpacked_i == val_i

        # Test Uint16
        val_u = 65000
        packed_u = binary_utils.pack_uint16(val_u)
        assert len(packed_u) == 2
        unpacked_u = struct.unpack('<H', packed_u)[0]
        assert unpacked_u == val_u

    def test_string_encoding(self):
        """
        Verifies that string packing handles encoding and padding correctly.
        """
        # Test fixed length string
        text = "Hello"
        length = 10
        packed = binary_utils.pack_string(text, length)
        
        assert len(packed) == length
        # Should be "Hello" followed by 5 null bytes
        assert packed == b'Hello\x00\x00\x00\x00\x00'