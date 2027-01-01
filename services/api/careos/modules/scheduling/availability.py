"""Explicit availability evidence. All intervals are half-open and timezone-aware."""

from datetime import datetime
from typing import Literal

from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling.models import ScheduledVisit

Availability = Literal["confirmed", "unavailable", "unknown"]


def availability_for(caregiver: Caregiver, visit: ScheduledVisit) -> Availability:
    start, end = visit.scheduled_start, visit.scheduled_end
    available: list[tuple[datetime, datetime]] = []
    for window in caregiver.availability_windows or []:
        left = datetime.fromisoformat(window["start"])
        right = datetime.fromisoformat(window["end"])
        if left >= end or right <= start:
            continue
        if not window["available"]:
            return "unavailable"
        available.append((left, right))
    covered_until = start
    for left, right in sorted(available):
        if left > covered_until:
            break
        covered_until = max(covered_until, right)
        if covered_until >= end:
            return "confirmed"
    return "unknown"
