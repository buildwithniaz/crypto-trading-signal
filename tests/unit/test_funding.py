from datetime import UTC, datetime, timedelta

from signalbot.collector.funding import unusual_spacing

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def check(*hours: float, first: float = 0) -> list[tuple[float, float, int]]:
    found = unusual_spacing(
        [T0 + timedelta(hours=h) for h in hours], T0 + timedelta(hours=first)
    )
    return [
        (
            round((gap.start - T0).total_seconds() / 3600, 2),
            round((gap.end - T0).total_seconds() / 3600, 2),
            gap.missing,
        )
        for gap in found
    ]


def test_regular_intervals_are_normal() -> None:
    assert check(0, 8, 16, 24) == []
    assert check(0, 1, 2, 3, 4) == []


def test_interval_changes_are_not_gaps() -> None:
    assert check(0, 8, 16, 20, 24, 28) == []  # 8h to 4h
    assert check(0, 4, 8, 16, 24, 32) == []  # 4h to 8h
    assert check(0, 8, 16, 17, 18, 26, 34) == []  # 8h to 1h and back


def test_missed_settlement_is_flagged() -> None:
    assert check(0, 8, 24, 32) == [(8, 24, 1)]
    assert check(0, 4, 8, 16, 20, 24) == [(8, 16, 1)]
    assert check(0, 1, 2, 5, 6, 7) == [(2, 5, 2)]


def test_several_long_gaps_in_a_row_are_flagged() -> None:
    assert check(0, 8, 24, 40, 48) == [(8, 24, 1), (24, 40, 1)]


def test_small_timing_differences_are_ignored() -> None:
    two_ms = 0.002 / 3600
    assert check(0, 8 + two_ms, 16 - two_ms, 24 + two_ms) == []


def test_missing_start_is_flagged() -> None:
    assert check(24, 32, 40) == [(0, 24, 3)]
    assert check(8, 16, 24) == []


def test_empty_or_single_settlement() -> None:
    assert check() == []
    assert check(4) == []
