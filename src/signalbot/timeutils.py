"""UTC time and candle boundaries. Timestamps are candle OPEN times."""

from datetime import UTC, datetime, timedelta

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
MILLISECOND = timedelta(milliseconds=1)

TIMEFRAMES: dict[str, timedelta] = {
    "1m": timedelta(minutes=1),  # only for tracking live signals; never stored
    "5m": timedelta(minutes=5),  # only for checking archive times; never collected
    "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30),
    "1h": timedelta(hours=1),
    "1d": timedelta(days=1),
}


def to_ms(value: datetime) -> int:
    if value.tzinfo is None:
        raise ValueError("datetime must have a timezone")
    # Integer arithmetic: float timestamps can be off by a millisecond.
    return (value - EPOCH) // MILLISECOND


def from_ms(value: int) -> datetime:
    return EPOCH + timedelta(milliseconds=value)


def floor_time(value: datetime, step: timedelta) -> datetime:
    return EPOCH + ((value - EPOCH) // step) * step


def ceil_time(value: datetime, step: timedelta) -> datetime:
    floored = floor_time(value, step)
    return floored if floored == value else floored + step


def last_closed_open(exchange_now: datetime, timeframe: str, delay: timedelta) -> datetime:
    """Open time of the newest candle with open + timeframe + delay <= exchange_now."""
    step = TIMEFRAMES[timeframe]
    return floor_time(exchange_now - delay, step) - step
