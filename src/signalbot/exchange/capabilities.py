"""What each exchange's public data can provide, and its crypto-only filter."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any


@dataclass(frozen=True)
class Capabilities:
    candle_page: int
    funding_page: int
    oi_page: int
    oi_timeframes: frozenset[str]
    # Returns True only for ordinary crypto contracts. Unknown labels are rejected.
    is_crypto: Callable[[Mapping[str, Any]], bool]
    # How far back the API goes; None = no known limit.
    funding_history: timedelta | None = None
    oi_history: timedelta | None = None
    has_oi_archive: bool = False
    # ccxt field with open interest in the BASE asset.
    oi_amount_field: str = "openInterestAmount"
    options: Mapping[str, Any] = field(default_factory=dict)


def _binance_is_crypto(info: Mapping[str, Any]) -> bool:
    return info.get("contractType") == "PERPETUAL" and info.get("underlyingType") == "COIN"


def _bybit_is_crypto(info: Mapping[str, Any]) -> bool:
    # Bybit uses "" for its main crypto contracts and "innovation" for newer coins.
    # Stocks, ETFs, commodities and forex have their own labels.
    return (
        info.get("contractType") == "LinearPerpetual"
        and info.get("symbolType") in ("", "innovation")
        and info.get("isPreListing") is False
    )


def _okx_is_crypto(info: Mapping[str, Any]) -> bool:
    # instCategory 1 = crypto, 3 = stocks, 4 = commodities.
    return info.get("instCategory") == "1" and info.get("ruleType") == "normal"


CAPABILITIES: dict[str, Capabilities] = {
    "binanceusdm": Capabilities(
        # Costs 2 of Binance's rate limit. 500 or more costs 5.
        candle_page=499,
        funding_page=1000,
        oi_page=500,
        oi_timeframes=frozenset({"30m", "1h"}),
        is_crypto=_binance_is_crypto,
        # The API keeps about a month; stay inside that. Older data: the archive.
        oi_history=timedelta(days=28),
        has_oi_archive=True,
    ),
    "bybit": Capabilities(
        candle_page=500,
        funding_page=200,
        oi_page=200,
        oi_timeframes=frozenset({"30m", "1h"}),
        is_crypto=_bybit_is_crypto,
        options={"defaultType": "swap", "fetchMarkets": {"types": ["linear"]}},
    ),
    "okx": Capabilities(
        candle_page=100,
        funding_page=100,
        oi_page=100,
        oi_timeframes=frozenset({"1h"}),  # OKX has no 30m open interest
        is_crypto=_okx_is_crypto,
        funding_history=timedelta(days=90),
        # OKX's limit isn't documented in ccxt. Nov 2024 was empty; a month is safe.
        oi_history=timedelta(days=28),
        # openInterestAmount is in contracts on OKX (0.01 BTC each for BTC).
        oi_amount_field="baseVolume",
        options={"defaultType": "swap", "fetchMarkets": {"types": ["swap"]}},
    ),
}
