from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from signalbot.config import load_config
from signalbot.exchange.capabilities import CAPABILITIES
from signalbot.exchange.client import InvalidData, PublicExchange, make_api, parse_candle
from signalbot.exchange.retry import AccessBlocked, RateLimited
from signalbot.timeutils import to_ms

RETRY = load_config().retry
T0 = datetime(2026, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
SYMBOL = "BTC/USDT:USDT"


def exchange(exchange_id: str, api: Any) -> PublicExchange:
    return PublicExchange(exchange_id, RETRY, api=api)


# --- public data only -----------------------------------------------------


def test_wrapper_only_exposes_public_market_data() -> None:
    methods = {
        name
        for name in dir(PublicExchange)
        if not name.startswith("_") and callable(getattr(PublicExchange, name))
    }
    assert methods == {
        "candles",
        "daily_quote_volumes",
        "funding",
        "mark_prices_5m",
        "markets",
        "open_interest",
        "quote",
        "server_time",
    }


@pytest.mark.parametrize("exchange_id", sorted(CAPABILITIES))
async def test_api_has_no_credentials_and_safe_settings(exchange_id: str) -> None:
    api = make_api(exchange_id)
    try:
        for name in ("apiKey", "secret", "password", "privateKey", "walletAddress", "token"):
            assert not getattr(api, name, None), name
        assert api.enableRateLimit is True
        assert api.options["maxRetriesOnFailure"] == 0
        assert api.number is str
        assert api.id == exchange_id
    finally:
        await api.close()


@pytest.mark.parametrize("exchange_id", sorted(CAPABILITIES))
async def test_api_tells_a_ban_from_a_rate_limit(exchange_id: str) -> None:
    api = make_api(exchange_id)
    try:
        with pytest.raises(AccessBlocked):
            api.handle_errors(418, "", "", "GET", {}, "", None, {}, None)
        with pytest.raises(RateLimited) as caught:
            api.handle_errors(429, "", "", "GET", {"Retry-After": "9"}, "", None, {}, None)
        assert caught.value.retry_after == 9
    finally:
        await api.close()


# --- crypto-only filters --------------------------------------------------


@pytest.mark.parametrize(
    ("exchange_id", "info", "expected"),
    [
        ("binanceusdm", {"contractType": "PERPETUAL", "underlyingType": "COIN"}, True),
        ("binanceusdm", {"contractType": "TRADIFI_PERPETUAL", "underlyingType": "EQUITY"}, False),
        ("binanceusdm", {"contractType": "TRADIFI_PERPETUAL", "underlyingType": "COMMODITY"}, False),
        ("binanceusdm", {"contractType": "PERPETUAL", "underlyingType": "INDEX"}, False),
        ("binanceusdm", {"contractType": "PERPETUAL", "underlyingType": "PREMARKET"}, False),
        ("binanceusdm", {}, False),
        ("bybit", {"contractType": "LinearPerpetual", "symbolType": "", "isPreListing": False}, True),
        (
            "bybit",
            {"contractType": "LinearPerpetual", "symbolType": "innovation", "isPreListing": False},
            True,
        ),
        (
            "bybit",
            {"contractType": "LinearPerpetual", "symbolType": "stock", "isPreListing": False},
            False,
        ),
        ("bybit", {"contractType": "LinearPerpetual", "symbolType": "", "isPreListing": True}, False),
        ("bybit", {"contractType": "LinearPerpetual", "isPreListing": False}, False),
        ("okx", {"instCategory": "1", "ruleType": "normal"}, True),
        ("okx", {"instCategory": "3", "ruleType": "normal"}, False),
        ("okx", {"instCategory": "4", "ruleType": "normal"}, False),
        ("okx", {"instCategory": "1", "ruleType": "pre_market"}, False),
        ("okx", {}, False),
    ],
)
def test_only_known_crypto_labels_pass(exchange_id: str, info: dict, expected: bool) -> None:
    assert CAPABILITIES[exchange_id].is_crypto(info) is expected


# --- parsing --------------------------------------------------------------


def test_candle_values_are_exact() -> None:
    candle = parse_candle([to_ms(T0), "0.1", "0.30000000000000001", "0.1", "0.2", "3"])
    assert candle.high == Decimal("0.30000000000000001")


@pytest.mark.parametrize(
    "values",
    [
        ("1", "0.9", "0.5", "0.8", "1"),  # high below open
        ("1", "2", "1.1", "1.5", "1"),  # low above open
        ("1", "2", "0", "1", "1"),  # price of zero
        ("1", "2", "0.5", "1", "-1"),  # negative volume
        ("1", "2", "0.5", "NaN", "1"),
        ("1", "2", "0.5", None, "1"),
    ],
)
def test_bad_candles_are_rejected(values: tuple) -> None:
    with pytest.raises(InvalidData):
        parse_candle([to_ms(T0), *values])


async def test_candles_are_sorted_deduplicated_and_kept_in_range() -> None:
    class Api:
        async def fetch_ohlcv(self, symbol, timeframe, since, limit, params):
            self.request = (since, limit, params)
            return [[to_ms(T0 + i * HOUR), "1", "1", "1", "1", "1"] for i in (2, 1, 1, 0, -1, 3)]

    api = Api()
    candles = await exchange("okx", api).candles(SYMBOL, "1h", T0, T0 + 2 * HOUR)
    assert [c.timestamp for c in candles] == [T0, T0 + HOUR, T0 + 2 * HOUR]
    # 1 ms past the end, because OKX's end time is exclusive.
    assert api.request == (to_ms(T0), 3, {"until": to_ms(T0 + 2 * HOUR) + 1})


async def test_oversized_request_is_rejected_instead_of_cut_off() -> None:
    with pytest.raises(ValueError, match="101"):
        await exchange("okx", None).candles(SYMBOL, "1h", T0, T0 + 100 * HOUR)


async def test_full_funding_pages_are_split_so_nothing_is_lost() -> None:
    # 20-minute funding: far more rows per window than one page can hold.
    all_rows = [
        {"timestamp": to_ms(T0 + timedelta(minutes=20 * i)), "fundingRate": "0.0001"}
        for i in range(600)
    ]

    class Api:
        async def fetch_funding_rate_history(self, symbol, since, limit, params):
            rows = [r for r in all_rows if since <= r["timestamp"] <= params["until"]]
            return rows[-limit:]  # newest rows first, like Bybit and OKX

    end = T0 + timedelta(minutes=20 * 599)
    rates = await exchange("okx", Api()).funding(SYMBOL, T0, end)
    assert len(rates) == 600


async def test_funding_keeps_the_exact_settlement_time() -> None:
    settled = T0 + timedelta(milliseconds=2)

    class Api:
        async def fetch_funding_rate_history(self, *args):
            return [{"timestamp": to_ms(settled), "fundingRate": "-0.00001516"}]

    rates = await exchange("binanceusdm", Api()).funding(SYMBOL, T0, T0 + HOUR)
    assert [(r.timestamp, r.rate) for r in rates] == [(settled, Decimal("-0.00001516"))]


@pytest.mark.parametrize(
    ("exchange_id", "expected"),
    [("binanceusdm", "3291507.56"), ("bybit", "3291507.56"), ("okx", "32915.0756")],
)
async def test_open_interest_is_in_the_base_asset(exchange_id: str, expected: str) -> None:
    class Api:
        async def fetch_open_interest_history(self, *args):
            return [
                {
                    "timestamp": to_ms(T0),
                    "openInterestAmount": "3291507.56",  # contracts on OKX
                    "baseVolume": "32915.0756",
                    "openInterestValue": None,
                }
            ]

    readings = await exchange(exchange_id, Api()).open_interest(SYMBOL, "1h", T0, T0)
    assert readings[0].amount == Decimal(expected)
