from datetime import UTC, datetime, timedelta

import pytest

from signalbot.timeutils import ceil_time, floor_time, from_ms, last_closed_open, to_ms

DELAY = timedelta(seconds=10)


def at(hour: int, minute: int = 0, second: int = 0, micro: int = 0) -> datetime:
    return datetime(2026, 3, 1, hour, minute, second, micro, tzinfo=UTC)


@pytest.mark.parametrize(
    ("timeframe", "now", "expected"),
    [
        # 12:00:10 is the first moment the candle that closed at 12:00 counts as closed.
        ("15m", at(12, 0, 9, 999_999), at(11, 30)),
        ("15m", at(12, 0, 10), at(11, 45)),
        ("30m", at(12, 0, 9), at(11, 0)),
        ("30m", at(12, 0, 10), at(11, 30)),
        ("1h", at(12, 0, 9), at(10)),
        ("1h", at(12, 0, 10), at(11)),
        ("1h", at(12, 59, 59), at(11)),
        ("15m", at(0, 0, 10), datetime(2026, 2, 28, 23, 45, tzinfo=UTC)),
    ],
)
def test_last_closed_open(timeframe: str, now: datetime, expected: datetime) -> None:
    assert last_closed_open(now, timeframe, DELAY) == expected


def test_millisecond_round_trip_is_exact() -> None:
    for value in (1_733_011_200_000, 1_795_939_200_002, 1_795_939_199_999):
        assert to_ms(from_ms(value)) == value


def test_time_without_timezone_is_rejected() -> None:
    with pytest.raises(ValueError):
        to_ms(datetime(2026, 1, 1))


def test_floor_and_ceil() -> None:
    step = timedelta(minutes=30)
    assert floor_time(at(12, 29), step) == at(12)
    assert ceil_time(at(12, 1), step) == at(12, 30)
    assert ceil_time(at(12, 30), step) == at(12, 30)
