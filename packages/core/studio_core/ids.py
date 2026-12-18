"""Identifier helpers: UUIDv7 (time-ordered) for ledger events (RFC 9562)."""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last = 0


def uuid7() -> uuid.UUID:
    """Time-ordered UUID: 48-bit Unix milliseconds, version 7, variant 10, random tail.

    Within one process, successive values are strictly increasing (the timestamp field is
    bumped when the clock does not move or goes backwards).
    """
    global _last
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last:
            ms = _last + 1
        _last = ms
    rand = int.from_bytes(os.urandom(10), "big")
    rand_a = rand >> 68  # 12 bits
    rand_b = rand & ((1 << 62) - 1)  # 62 bits
    value = (ms & ((1 << 48) - 1)) << 80 | 0x7 << 76 | rand_a << 64 | 0b10 << 62 | rand_b
    return uuid.UUID(int=value)
