"""Local recurrence preserves wall-clock time and rejects unsafe DST times."""

from datetime import UTC, date, datetime

import pytest

from careos.core.errors import ConflictError, ValidationError
from careos.modules.scheduling.recurrence_time import plan_timezone, resolve_wall_time
from careos.modules.scheduling.service import GenerationWindow, _materialize_occurrences


def test_local_daily_recurrence_preserves_hour_across_spring_transition() -> None:
    start = date(2026, 3, 7)
    rule = {"rrule": "FREQ=DAILY;COUNT=3", "start_hour": 9, "timezone": "America/New_York"}
    assert _materialize_occurrences(rule, GenerationWindow(start, date(2026, 3, 9)), start) == [
        datetime(2026, 3, 7, 14, tzinfo=UTC),
        datetime(2026, 3, 8, 13, tzinfo=UTC),
        datetime(2026, 3, 9, 13, tzinfo=UTC),
    ]


@pytest.mark.parametrize(
    ("day", "hour"),
    [(date(2026, 3, 8), 2), (date(2026, 11, 1), 1)],
)
def test_ambiguous_and_nonexistent_occurrences_block(day: date, hour: int) -> None:
    rule = {
        "rrule": "FREQ=DAILY;COUNT=1",
        "start_hour": hour,
        "start_minute": 30,
        "timezone": "America/New_York",
    }
    with pytest.raises(ConflictError):
        _materialize_occurrences(rule, GenerationWindow(day, day), day)


def test_legacy_utc_and_plan_anchor_are_preserved() -> None:
    start = date(2026, 3, 7)
    rule = {"rrule": "FREQ=DAILY;COUNT=3", "start_hour": 9}
    assert _materialize_occurrences(
        rule, GenerationWindow(date(2026, 3, 8), date(2026, 3, 12)), start
    ) == [datetime(2026, 3, 8, 9, tzinfo=UTC), datetime(2026, 3, 9, 9, tzinfo=UTC)]


def test_local_midnight_maps_to_previous_utc_date_in_positive_offset() -> None:
    zone = plan_timezone({"timezone": "Pacific/Auckland"})
    assert resolve_wall_time(datetime(2026, 12, 10), zone) == datetime(
        2026, 12, 9, 11, tzinfo=UTC
    )


@pytest.mark.parametrize("value", ["Invalid/Zone", "../UTC", "", 123])
def test_invalid_timezone_fails_closed(value: object) -> None:
    with pytest.raises(ValidationError):
        plan_timezone({"timezone": value})


def test_local_rule_cannot_replace_plan_anchor() -> None:
    day = date(2026, 3, 7)
    rule = {
        "rrule": "DTSTART:20260301T090000\nRRULE:FREQ=DAILY;COUNT=3",
        "timezone": "America/New_York",
    }
    with pytest.raises(ConflictError):
        _materialize_occurrences(rule, GenerationWindow(day, day), day)
