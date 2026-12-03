"""Live 4h scans for H3 and H3-fast. Never calculates returns.

One coin is in memory at a time, plus BTC's 4h table. The signals come from
round 2's own code (`find_signals` and `find_trends`), unchanged.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

import pandas as pd

from signalbot.config import AppConfig
from signalbot.features.indicators import channel
from signalbot.features.library import CoinData, compute_features
from signalbot.features.timeframes import BAR, STEPS
from signalbot.marketdata.candles import load_candles
from signalbot.marketdata.funding import load_funding
from signalbot.marketdata.scope import live_scope
from signalbot.regime.classifier import classify
from signalbot.scanner.live_strategies import TREND_STRATEGIES, LiveStrategy
from signalbot.scanner.scan import (
    Candidate,
    ScanResult,
    _conditions,
    _latest_funding,
    _stale,
    btc_symbol,
)
from signalbot.setups.base import SetupInput, find_signals

FOUR_HOURS = STEPS["4h"]

# Each coin and its watchlist rank. A rank of None means it was added without one.
Ranked = Sequence[tuple[str, int | None]]


def is_4h_close(t: pd.Timestamp | datetime) -> bool:
    return pd.Timestamp(t) == pd.Timestamp(t).floor(FOUR_HOURS)


def scan_trends_live(  # noqa: ANN201
    engine,  # noqa: ANN001
    config: AppConfig,
    exchange: str,
    now: datetime,
    ranked: Ranked,
    names: Sequence[str],
) -> ScanResult:
    """`now` must be exchange time. `ranked` must be a fresh watchlist."""
    scope = live_scope(now)
    decision_time = pd.Timestamp(now).floor(BAR)

    def load(symbol: str) -> CoinData:
        candles = load_candles(engine, exchange, [symbol], "15m", scope)[symbol]
        funding = load_funding(engine, exchange, [symbol], scope)[symbol]
        return CoinData(symbol, candles, decision_time, funding)

    btc = btc_symbol([symbol for symbol, _ in ranked])
    chosen = {name: TREND_STRATEGIES[name] for name in names if name in TREND_STRATEGIES}
    return scan_trends(load, ranked, btc, config, f"{exchange}:rest", chosen)


def scan_trends(
    load: Callable[[str], CoinData],
    ranked: Ranked,
    btc: str,
    config: AppConfig,
    source: str,
    strategies: Mapping[str, LiveStrategy] = TREND_STRATEGIES,
) -> ScanResult:
    """Signals at the 4h close that just happened. Nothing at other times."""
    coin = load(btc)
    result = ScanResult(coin.end.to_pydatetime())
    if not is_4h_close(coin.end) or not strategies:
        return result
    if why := _stale(coin, config):
        result.skipped["all"] = f"BTC: {why}"
        return result
    btc_table = compute_features(coin)["4h"]
    widest = max(item.top for item in strategies.values())
    for symbol, rank in ranked:
        if rank is None or rank > widest:
            continue
        del coin  # free it before loading the next one
        coin = load(symbol)
        if coin.end.to_pydatetime() != result.decision_time:
            raise ValueError("every coin must use the same decision time")
        usable = [item for item in strategies.values() if rank <= item.top]
        found = _scan_coin(coin, btc_table, symbol == btc, config, source, usable)
        if isinstance(found, str):
            result.skipped[symbol] = found
        else:
            result.candidates.extend(found)
    return result


def with_channel(table: pd.DataFrame, length: int) -> pd.DataFrame:
    """Add a channel the features don't include, using the same calculation."""
    name = f"channel_high_{length}"
    if name in table:
        return table
    extra = channel(table, length).add_prefix("channel_").add_suffix(f"_{length}")
    return pd.concat([table, extra], axis=1)


def _scan_coin(
    coin: CoinData,
    btc_table: pd.DataFrame,
    is_btc: bool,
    config: AppConfig,
    source: str,
    strategies: Sequence[LiveStrategy],
) -> list[Candidate] | str:
    if why := _stale(coin, config):
        return why
    t = coin.end
    tables = dict(compute_features(coin))
    for item in strategies:
        if item.extra_channel:
            tables["4h"] = with_channel(tables["4h"], item.extra_channel)
    regime = classify(
        tables["4h"],
        btc_table,
        tables["15m"].index,
        is_btc=is_btc,
        block_alt_longs=config.regime.block_alt_longs_in_btc_downtrend,
    )
    past_atr, past_volume = _conditions(tables["15m"], t)
    found = []
    for item in strategies:
        signals = find_signals(item.strategy, item.variant, SetupInput(tables, regime))
        if t not in signals.index:
            continue
        row = signals.loc[t]
        found.append(
            Candidate(
                symbol=coin.symbol,
                strategy=item.name,
                variant=item.variant.name,
                direction="long" if row["direction"] > 0 else "short",
                price=float(row["price"]),
                stop=float(row["stop"]),
                target_r=None,
                regime=int(row["regime"]),
                decision_time=t.to_pydatetime(),
                candles_until=t.to_pydatetime(),
                candles_source=source,
                funding_until=_latest_funding(coin).to_pydatetime(),
                funding_source=source,
                oi_status="not used",
                oi_until=None,
                oi_source=None,
                timeframe=item.strategy.timeframe,
                time_limit=item.variant.hold.to_pytimedelta(),
                atr=float(row["atr"]),
                past_atr=past_atr,
                past_volume=past_volume,
            )
        )
    return found
