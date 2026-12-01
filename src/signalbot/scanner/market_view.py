"""The current market, for the daily summary. Never calculates returns.

This is information only. Missing or old data is shown as unavailable, and an
older value is never used instead.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from signalbot.config import AppConfig
from signalbot.features.funding import LAG, funding_features
from signalbot.features.library import CoinData, compute_features
from signalbot.features.timeframes import BAR
from signalbot.marketdata.candles import load_candles
from signalbot.marketdata.funding import FundingHistory, load_funding
from signalbot.marketdata.scope import live_scope
from signalbot.marketdata.universe import load_live_watchlist
from signalbot.regime.classifier import Regime, classify
from signalbot.scanner.scan import btc_symbol, latest_candle_is_missing

# Higher, or lower, than at least this share of the coin's previous 90 days.
EXTREME = 0.9


@dataclass(frozen=True)
class FundingExtreme:
    symbol: str
    rate: float  # converted to 8 hours
    share: float  # of the coin's previous 90 days that it's above or below
    settled: datetime


@dataclass(frozen=True)
class MarketView:
    time: datetime
    source: str
    watchlist_as_of: datetime | None = None
    watchlist_fresh: bool = False
    watchlist: list[str] = field(default_factory=list)
    btc_regime: str | None = None  # None if it's unavailable
    btc_until: datetime | None = None
    highest: list[FundingExtreme] = field(default_factory=list)
    lowest: list[FundingExtreme] = field(default_factory=list)
    no_funding: list[str] = field(default_factory=list)


def live_market_view(  # noqa: ANN201
    engine, config: AppConfig, exchange: str, now: datetime  # noqa: ANN001
) -> MarketView:
    """`now` must be exchange time, not this PC's clock."""
    scope = live_scope(now)
    t = pd.Timestamp(now).floor(BAR)
    source = f"{exchange}:rest"
    saved = load_live_watchlist(engine, exchange, scope)
    if saved is None:
        return MarketView(t.to_pydatetime(), source)
    as_of, symbols = saved
    btc = btc_symbol(symbols)
    candles = load_candles(engine, exchange, [btc], "15m", scope)[btc]
    funding = load_funding(engine, exchange, symbols, scope)
    fresh = now - as_of <= timedelta(hours=config.freshness.watchlist_max_age_hours)
    return market_view(CoinData(btc, candles, t), funding, symbols, as_of, fresh, source)


def market_view(
    btc: CoinData,
    funding: Mapping[str, FundingHistory],
    symbols: Sequence[str],
    watchlist_as_of: datetime,
    watchlist_fresh: bool,
    source: str,
) -> MarketView:
    t = btc.end
    regime, until = _btc_regime(btc)
    highest, lowest, missing = [], [], []
    for symbol in symbols:
        history = funding[symbol]
        row = funding_features(history, pd.DatetimeIndex([t])).iloc[0]
        above, below = float(row["funding_above"]), float(row["funding_below"])
        rate = float(row["funding_8h"])
        if not all(math.isfinite(value) for value in (above, below, rate)):
            missing.append(symbol)
            continue
        settled = history.rates.index[history.rates.index <= t - LAG][-1].to_pydatetime()
        if above >= EXTREME:
            highest.append(FundingExtreme(symbol, rate, above, settled))
        if below >= EXTREME:
            lowest.append(FundingExtreme(symbol, rate, below, settled))
    return MarketView(
        time=t.to_pydatetime(),
        source=source,
        watchlist_as_of=watchlist_as_of,
        watchlist_fresh=watchlist_fresh,
        watchlist=list(symbols),
        btc_regime=regime,
        btc_until=until,
        highest=sorted(highest, key=lambda item: -item.share),
        lowest=sorted(lowest, key=lambda item: -item.share),
        no_funding=missing,
    )


def _btc_regime(btc: CoinData) -> tuple[str | None, datetime | None]:
    if latest_candle_is_missing(btc):
        return None, None
    table = compute_features(btc)["4h"]
    times = pd.DatetimeIndex([btc.end])
    found = classify(table, table, times, is_btc=True, block_alt_longs=True)
    regime = Regime(int(found["btc_regime"].iloc[0]))
    if regime == Regime.UNKNOWN:
        return None, None
    return regime.name, btc.end.floor("4h").to_pydatetime()
