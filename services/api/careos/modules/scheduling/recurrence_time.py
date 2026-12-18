"""Explicit plan timezones and unambiguous wall-clock conversion."""

from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from careos.core.errors import ConflictError, ValidationError


@lru_cache(maxsize=1)
def _known_zones() -> frozenset[str]:
    return frozenset(available_timezones())


def plan_timezone(rule: dict[str, Any]) -> ZoneInfo:
    name = rule.get("timezone", "UTC")
    if not isinstance(name, str) or not name or len(name) > 128:
        raise ValidationError("Care plan timezone must be an IANA timezone name")
    if name != "UTC" and ("/" not in name or name not in _known_zones()):
        raise ValidationError("Unknown care plan timezone", details={"timezone": name})
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError("Unknown care plan timezone", details={"timezone": name}) from exc


def resolve_wall_time(value: datetime, zone: ZoneInfo) -> datetime:
    """Return the unique UTC instant; reject DST gaps and repeated hours."""
    if value.tzinfo is not None:
        raise ValueError("Expected a naive local wall-clock time")
    candidates: set[datetime] = set()
    try:
        for fold in (0, 1):
            instant = value.replace(tzinfo=zone, fold=fold).astimezone(UTC)
            if instant.astimezone(zone).replace(tzinfo=None) == value:
                candidates.add(instant)
    except OverflowError as exc:
        raise ValidationError("Local time outside supported date range") from exc
    if len(candidates) != 1:
        raise ConflictError(
            "Local visit time is ambiguous or does not exist; review the recurrence",
            details={
                "timezone": zone.key,
                "local_time": value.isoformat(),
                "reason": "ambiguous" if candidates else "nonexistent",
            },
        )
    return next(iter(candidates))
