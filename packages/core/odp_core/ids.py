"""Identifier helpers.

ODP uses UUIDv7 for database and request identifiers. Python's stdlib does not
provide UUIDv7, so this module implements the RFC 9562 layout directly.
"""

from __future__ import annotations

import secrets
import time
import uuid

_UUID7_VERSION = 0x7
_UUID7_VARIANT = 0b10
_UUID7_RAND_A_BITS = 12
_UUID7_RAND_B_BITS = 62
_UUID7_TIMESTAMP_MASK = (1 << 48) - 1


def uuid7() -> uuid.UUID:
    """Return a time-ordered UUIDv7.

    The timestamp occupies the high 48 bits, which keeps identifiers sortable
    at millisecond granularity. Randomness fills the remaining bits.
    """

    timestamp_ms = time.time_ns() // 1_000_000
    value = (timestamp_ms & _UUID7_TIMESTAMP_MASK) << 80
    value |= _UUID7_VERSION << 76
    value |= secrets.randbits(_UUID7_RAND_A_BITS) << 64
    value |= _UUID7_VARIANT << 62
    value |= secrets.randbits(_UUID7_RAND_B_BITS)
    return uuid.UUID(int=value)


def uuid7_timestamp_ms(value: uuid.UUID) -> int:
    """Extract the Unix millisecond timestamp from a UUIDv7."""

    if value.version != 7:
        raise ValueError("not a UUIDv7")
    return (value.int >> 80) & _UUID7_TIMESTAMP_MASK
