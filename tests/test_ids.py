from __future__ import annotations

import time

from odp_core.ids import uuid7, uuid7_timestamp_ms


def test_uuid7_version_and_variant() -> None:
    value = uuid7()

    assert value.version == 7
    assert value.variant == "specified in RFC 4122"


def test_uuid7_timestamp_is_close_to_now() -> None:
    before_ms = time.time_ns() // 1_000_000
    value = uuid7()
    after_ms = time.time_ns() // 1_000_000

    assert before_ms <= uuid7_timestamp_ms(value) <= after_ms


def test_uuid7_values_are_unique() -> None:
    assert len({uuid7() for _ in range(100)}) == 100
