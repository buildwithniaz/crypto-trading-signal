from datetime import UTC, datetime, timedelta

import pytest

from signalbot.collector.freshness import oldest_allowed, watchlist_is_fresh
from signalbot.collector.scheduler import most_recent
from signalbot.config import load_config
from signalbot.db.repository import Series

CONFIG = load_config().freshness
BTC = "BTC/USDT:USDT"


def at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 3, 1, hour, minute, second, tzinfo=UTC)


@pytest.mark.parametrize(
    ("timeframe", "now", "expected"),
    [
        # Within 2 minutes of the close, the previous candle is still accepted.
        ("15m", at(12, 1, 59), at(11, 30)),
        ("15m", at(12, 2), at(11, 45)),
        ("1h", at(12, 1, 59), at(10)),
        ("1h", at(12, 2), at(11)),
    ],
)
def test_newest_closed_candle_is_required(timeframe, now, expected) -> None:
    series = Series("candles", "binanceusdm", BTC, timeframe)
    assert oldest_allowed(series, CONFIG, now) == expected


def test_funding_and_open_interest() -> None:
    funding = Series("funding", "binanceusdm", BTC)
    assert oldest_allowed(funding, CONFIG, at(12)) == at(3)
    interest = Series("open_interest", "binanceusdm", BTC, "30m", "binanceusdm:rest")
    assert oldest_allowed(interest, CONFIG, at(12, 10)) == at(11)


def test_watchlist_age() -> None:
    assert watchlist_is_fresh(at(0), CONFIG, at(0) + timedelta(hours=26))
    assert not watchlist_is_fresh(at(0), CONFIG, at(0) + timedelta(hours=26, seconds=1))


def test_most_recent_daily_time() -> None:
    daily = at(0, 15).time()
    assert most_recent(daily, at(0, 15)) == at(0, 15)
    assert most_recent(daily, at(0, 14, 59)) == at(0, 15) - timedelta(days=1)
    assert most_recent(daily, at(23)) == at(0, 15)
