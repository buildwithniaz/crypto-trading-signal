"""Find setups on the latest closed 15m bar. Prints nothing and sends nothing.

This uses the same signal code as the backtester. It never calculates returns.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from signalbot.config import AppConfig
from signalbot.features.funding import LAG as FUNDING_LAG
from signalbot.features.library import CoinData, compute_features
from signalbot.features.timeframes import BAR
from signalbot.marketdata.candles import load_candles
from signalbot.marketdata.funding import load_funding
from signalbot.marketdata.oi import OpenInterestHistory, OpenInterestReader
from signalbot.marketdata.scope import live_scope
from signalbot.marketdata.universe import load_live_watchlist
from signalbot.regime.classifier import classify
from signalbot.setups.base import SetupInput, find_signals
from signalbot.setups.library import STRATEGIES


@dataclass(frozen=True)
class Candidate:
    """A possible setup. It isn't approved or a recommendation.

    The data times and sources are always included.
    """

    symbol: str
    strategy: str
    variant: str
    direction: str
    price: float  # the signal bar's close, not an entry price
    stop: float
    target_r: float
    regime: int
    decision_time: datetime
    candles_until: datetime
    candles_source: str
    funding_until: datetime
    funding_source: str
    oi_status: str  # OI never stops a signal here, even if it's blocked
    oi_until: datetime | None
    oi_source: str | None


@dataclass(frozen=True)
class ScanResult:
    decision_time: datetime
    candidates: list[Candidate] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # coin (or "all") -> why


def scan(engine, config: AppConfig, exchange: str, now: datetime) -> ScanResult:  # noqa: ANN001
    """`now` must be exchange time, not this PC's clock."""
    scope = live_scope(now)
    saved = load_live_watchlist(engine, exchange, scope)
    decision_time = pd.Timestamp(now).floor(BAR)
    if saved is None:
        return ScanResult(decision_time.to_pydatetime(), skipped={"all": "no watchlist"})
    as_of, symbols = saved
    if now - as_of > timedelta(hours=config.freshness.watchlist_max_age_hours):
        return ScanResult(decision_time.to_pydatetime(), skipped={"all": "the watchlist is old"})

    btc = btc_symbol(symbols)
    wanted = list(dict.fromkeys([btc, *symbols]))
    candles = load_candles(engine, exchange, wanted, "15m", scope)
    funding = load_funding(engine, exchange, wanted, scope)
    excluded = [item.day for item in config.open_interest.excluded_days]
    interest = OpenInterestReader(engine, exchange, excluded).load(scope)
    coins = {
        symbol: CoinData(symbol, candles[symbol], decision_time, funding[symbol], interest)
        for symbol in wanted
    }
    return scan_coins(coins, symbols, btc, config, interest, f"{exchange}:rest")


def btc_symbol(symbols: list[str]) -> str:
    """BTC's perpetual contract on this exchange, which every regime needs."""
    return next((s for s in symbols if s.startswith("BTC/USDT")), "BTC/USDT:USDT")


def scan_coins(
    coins: Mapping[str, CoinData],
    symbols: list[str],
    btc: str,
    config: AppConfig,
    interest: OpenInterestHistory,
    source: str,
) -> ScanResult:
    """Scan data that's already loaded. Stale candles or funding mean no signal."""
    t = coins[btc].end
    result = ScanResult(t.to_pydatetime())
    if why := _stale(coins[btc], config):
        result.skipped["all"] = f"BTC: {why}"
        return result
    btc_table = compute_features(coins[btc])["4h"]

    for symbol in symbols:
        coin = coins[symbol]
        if why := _stale(coin, config):
            result.skipped[symbol] = why
            continue
        tables = compute_features(coin)
        regime = classify(
            tables["4h"],
            btc_table,
            tables["15m"].index,
            is_btc=symbol == btc,
            block_alt_longs=config.regime.block_alt_longs_in_btc_downtrend,
        )
        oi = interest.as_of(symbol, t.to_pydatetime())
        for strategy in STRATEGIES.values():
            for variant in strategy.variants:
                signals = find_signals(strategy, variant, SetupInput(tables, regime))
                if t not in signals.index:
                    continue
                row = signals.loc[t]
                result.candidates.append(
                    Candidate(
                        symbol=symbol,
                        strategy=strategy.name,
                        variant=variant.name,
                        direction="long" if row["direction"] > 0 else "short",
                        price=float(row["price"]),
                        stop=float(row["stop"]),
                        target_r=variant.target_r,
                        regime=int(row["regime"]),
                        decision_time=t.to_pydatetime(),
                        candles_until=t.to_pydatetime(),
                        candles_source=source,
                        funding_until=_latest_funding(coin).to_pydatetime(),
                        funding_source=source,
                        oi_status=oi.status,
                        oi_until=oi.latest.timestamp if oi.latest else None,
                        oi_source=oi.latest.source if oi.latest else None,
                    )
                )
    return result


def _latest_funding(coin: CoinData) -> pd.Timestamp | None:
    """The newest settlement the features could use, after their 1-minute lag."""
    settled = coin.funding.rates.index
    settled = settled[settled <= coin.end - FUNDING_LAG]
    return settled[-1] if len(settled) else None


def _stale(coin: CoinData, config: AppConfig) -> str | None:
    closes = coin.candles.index + BAR
    if coin.end not in closes:
        return "the latest candle is missing"
    latest = _latest_funding(coin)
    if latest is None:
        return "no funding data"
    if coin.end - latest > pd.Timedelta(hours=config.freshness.funding_max_age_hours):
        return "funding is old"
    return None
