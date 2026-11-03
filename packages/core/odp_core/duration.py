"""ISO-8601 duration parsing shared by retry and compensation policies."""

from __future__ import annotations

import re
from typing import Any

_DURATION = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?"
    r"(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$"
)


def parse_duration_seconds(value: Any) -> float | None:
    """Return a duration in seconds, or ``None`` when the value is invalid.

    Supports numeric seconds and the ISO-8601 day/time form used by the pack
    schema (for example ``PT24H``, ``P7D``, or ``PT1H30M``).
    """

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0.0, float(value))
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    match = _DURATION.fullmatch(text)
    if match is None or not any(match.groups()):
        return None
    days = float(match.group("days") or 0)
    hours = float(match.group("hours") or 0)
    minutes = float(match.group("minutes") or 0)
    seconds = float(match.group("seconds") or 0)
    return days * 86_400 + hours * 3_600 + minutes * 60 + seconds


__all__ = ["parse_duration_seconds"]
