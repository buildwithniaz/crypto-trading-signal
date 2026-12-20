"""Prices that fail any check are never used."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from bot_helpers import COIN, MINUTE, T0
from bot_prices import FakeExchange, candle, quarter

from signalbot.bot.prices import PriceFeed, Unverified
from signalbot.config import load_config
from signalbot.exchange.client import InvalidData, PublicExchange, Quote

CONFIG = load_config()
QUARTER = 15 * MINUTE


def feed(exchange: FakeExchange) -> PriceFeed:
    return PriceFeed(exchange, CONFIG.telegram, exchange.collected)


async def test_recent_candles_that_match_the_quote_are_used() -> None:
    exchange = FakeExchange(T0 + 3 * MINUTE + timedelta(seconds=6))
    found = await feed(exchange).minutes(COIN, T0 + MINUTE)
    assert [c.timestamp for c in found.candles] == [T0 + MINUTE, T0 + 2 * MINUTE]
    assert found.known_at == exchange.now
    assert found.source == "binanceusdm:rest 1m"


async def test_a_candle_that_is_still_open_is_never_used() -> None:
    exchange = FakeExchange(T0 + MINUTE + timedelta(seconds=4))
    assert (await feed(exchange).minutes(COIN, T0)).candles == []
    exchange.now += timedelta(seconds=1)
    assert len((await feed(exchange).minutes(COIN, T0)).candles) == 1


async def test_a_missing_candle_means_no_price() -> None:
    exchange = FakeExchange(T0 + 3 * MINUTE + timedelta(seconds=6))
    exchange.missing.add(T0 + MINUTE)
    with pytest.raises(Unverified, match="missing"):
        await feed(exchange).minutes(COIN, T0 + 2 * MINUTE)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"bid": Decimal(102), "ask": Decimal(102)}, "too far apart"),
        ({"bid": Decimal(98), "ask": Decimal(98)}, "too far apart"),
        ({"timestamp": T0 - MINUTE}, "too old"),
        ({"timestamp": T0 + 10 * MINUTE}, "too old"),
    ],
)
async def test_the_quote_must_be_recent_and_close(change: dict[str, Any], why: str) -> None:
    exchange = FakeExchange(T0 + 2 * MINUTE + timedelta(seconds=6))
    quote = {"timestamp": exchange.now, "bid": Decimal(100), "ask": Decimal(100)}
    exchange.quoted = Quote(**(quote | change))
    with pytest.raises(Unverified, match=why):
        await feed(exchange).minutes(COIN, T0)


async def test_a_bad_quote_means_no_price() -> None:
    exchange = FakeExchange(T0 + 2 * MINUTE + timedelta(seconds=6))
    exchange.quoted = InvalidData("made up")
    with pytest.raises(Unverified, match="bad quote"):
        await feed(exchange).minutes(COIN, T0)


# --- after the bot was off ---------------------------------------------------


async def test_old_candles_must_match_the_collector() -> None:
    exchange = FakeExchange(T0 + 2 * QUARTER + timedelta(seconds=30))
    with pytest.raises(Unverified, match="waiting for the collector"):
        await feed(exchange).minutes(COIN, T0 + MINUTE)

    exchange.saved[T0] = quarter(exchange, T0)
    found = await feed(exchange).minutes(COIN, T0 + MINUTE)
    # Only up to the last matching period, because the next one isn't checked.
    assert found.candles[0].timestamp == T0 + MINUTE
    assert found.candles[-1].timestamp == T0 + 14 * MINUTE

    exchange.saved[T0 + QUARTER] = quarter(exchange, T0 + QUARTER)
    found = await feed(exchange).minutes(COIN, T0 + MINUTE)
    assert found.candles[-1].timestamp == T0 + 29 * MINUTE


@pytest.mark.parametrize("field", ["open", "high", "low", "close"])
async def test_any_difference_from_the_collector_means_no_price(field: str) -> None:
    exchange = FakeExchange(T0 + 2 * QUARTER + timedelta(seconds=30))
    saved = quarter(exchange, T0)
    values = {name: getattr(saved, name) for name in ("open", "high", "low", "close")}
    values[field] += Decimal("0.01")
    exchange.saved[T0] = candle(T0, **values)
    with pytest.raises(Unverified, match="don't match"):
        await feed(exchange).minutes(COIN, T0)


async def test_catching_up_continues_to_the_newest_candle() -> None:
    exchange = FakeExchange(T0 + 2 * QUARTER + MINUTE + timedelta(seconds=10))
    for start in (T0, T0 + QUARTER):
        exchange.saved[start] = quarter(exchange, start)
    found = await feed(exchange).minutes(COIN, T0 + MINUTE)
    assert found.candles[-1].timestamp == T0 + 2 * QUARTER
    # If the quote fails, only the candles that match the collector are used.
    exchange.quoted = InvalidData("made up")
    found = await feed(exchange).minutes(COIN, T0 + MINUTE)
    assert found.candles[-1].timestamp == T0 + 29 * MINUTE


async def test_a_long_gap_is_checked_one_page_at_a_time() -> None:
    exchange = FakeExchange(T0 + timedelta(hours=30, seconds=10))
    for number in range(120):
        start = T0 + number * QUARTER
        exchange.saved[start] = quarter(exchange, start)
    at, seen = T0 + 7 * MINUTE, 0
    while at < T0 + timedelta(hours=29, minutes=50):
        found = await feed(exchange).minutes(COIN, at)
        assert found.candles[0].timestamp == at
        at = found.candles[-1].timestamp + MINUTE
        seen += 1
    assert seen == 4
    assert max(exchange.requested) <= 499


# --- the exchange's quote ---------------------------------------------------


class FakeApi:
    def __init__(self, **row: Any) -> None:
        self.row = {
            "symbol": "SOLUSDT", "bidPrice": "100.1", "askPrice": "100.2",
            "time": 1_800_000_000_000,
        } | row

    async def load_markets(self) -> None: ...

    def market(self, symbol: str) -> dict[str, Any]:
        return {"symbol": COIN, "id": "SOLUSDT", "swap": True, "linear": True, "settle": "USDT"}

    async def fapiPublicGetTickerBookTicker(self, params: dict[str, str]) -> dict[str, Any]:
        assert params == {"symbol": "SOLUSDT"}
        return self.row


async def test_a_quote_is_exact_and_has_a_time() -> None:
    quote = await PublicExchange("binanceusdm", CONFIG.retry, api=FakeApi()).quote(COIN)
    assert quote == Quote(
        datetime.fromisoformat("2027-01-15T08:00:00Z"), Decimal("100.1"), Decimal("100.2")
    )


@pytest.mark.parametrize(
    "row",
    [
        {"symbol": "SOLUSDC"},
        {"symbol": None},
        {"bidPrice": "101"},
        {"bidPrice": "0"},
        {"askPrice": "NaN"},
    ],
)
async def test_a_wrong_quote_is_rejected(row: dict[str, Any]) -> None:
    with pytest.raises(InvalidData):
        await PublicExchange("binanceusdm", CONFIG.retry, api=FakeApi(**row)).quote(COIN)


async def test_quotes_never_come_from_another_market() -> None:
    exchange = PublicExchange("binanceusdm", CONFIG.retry, api=FakeApi())
    with pytest.raises(InvalidData):
        await exchange.quote("SOL/USDT")
    with pytest.raises(InvalidData):
        await PublicExchange("bybit", CONFIG.retry, api=FakeApi()).quote(COIN)
