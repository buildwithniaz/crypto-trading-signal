"""Find setups on the latest closed 15m bar. Prints nothing and sends nothing.

`scan` loads every coin at once, with open interest. `scan_one_by_one` uses
less memory and no open interest. Both use `scan_coin`, so their signals match.

This uses the same signal code as the backtester. It never calculates returns.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from signalbot.backtest.market import MIN_VOLUME_BARS, VOLUME_BARS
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
    target_r: float | None  # None means no target
    regime: int
    decision_time: datetime
    candles_until: datetime
    candles_source: str
    funding_until: datetime
    funding_source: str
    oi_status: str  # OI never stops a signal here, even if it's blocked
    oi_until: datetime | None
    oi_source: str | None
    timeframe: str
    time_limit: timedelta | None  # None means no time limit
    atr: float  # the one the stop distance is checked against
    # For estimating slippage, as in the backtester. None if unknown.
    past_atr: float | None  # 15m ATR / close
    past_volume: float | None  # median dollar volume per 15m bar over 24 hours
    # Only for portfolios, such as T6: its weight, watchlist rank and score.
    weight: float | None = None
    rank: int | None = None
    score: float | None = None


@dataclass(frozen=True)
class ScanResult:
    decision_time: datetime
    candidates: list[Candidate] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # coin (or "all") -> why


def scan(engine, config: AppConfig, exchange: str, now: datetime) -> ScanResult:  # noqa: ANN001
    """`now` must be exchange time, not this PC's clock."""
    scope = live_scope(now)
    decision_time = pd.Timestamp(now).floor(BAR)
    symbols = _fresh_watchlist(engine, config, exchange, now)
    if isinstance(symbols, str):
        return ScanResult(decision_time.to_pydatetime(), skipped={"all": symbols})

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


def scan_live_one_by_one(  # noqa: ANN201
    engine, config: AppConfig, exchange: str, now: datetime, variants: Mapping[str, str]  # noqa: ANN001
) -> ScanResult:
    """For the bot: one variant per strategy, and no open interest.

    `now` must be exchange time, not this PC's clock.
    """
    scope = live_scope(now)
    decision_time = pd.Timestamp(now).floor(BAR)
    symbols = _fresh_watchlist(engine, config, exchange, now)
    if isinstance(symbols, str):
        return ScanResult(decision_time.to_pydatetime(), skipped={"all": symbols})

    def load(symbol: str) -> CoinData:
        candles = load_candles(engine, exchange, [symbol], "15m", scope)[symbol]
        funding = load_funding(engine, exchange, [symbol], scope)[symbol]
        return CoinData(symbol, candles, decision_time, funding)

    btc = btc_symbol(symbols)
    return scan_one_by_one(load, symbols, btc, config, f"{exchange}:rest", variants)


def scan_one_by_one(
    load: Callable[[str], CoinData],
    symbols: Sequence[str],
    btc: str,
    config: AppConfig,
    source: str,
    variants: Mapping[str, str],
) -> ScanResult:
    """Keep only one coin in memory at a time, plus BTC's 4h table."""
    coin = load(btc)
    result = ScanResult(coin.end.to_pydatetime())
    if why := _stale(coin, config):
        result.skipped["all"] = f"BTC: {why}"
        return result
    btc_table = compute_features(coin)["4h"]
    for symbol in symbols:
        del coin  # free it before loading the next one
        coin = load(symbol)
        if coin.end.to_pydatetime() != result.decision_time:
            raise ValueError("every coin must use the same decision time")
        _add(
            result, symbol,
            scan_coin(coin, btc_table, symbol == btc, config, None, source, variants),
        )
    return result


def _fresh_watchlist(  # noqa: ANN202
    engine, config: AppConfig, exchange: str, now: datetime  # noqa: ANN001
) -> list[str] | str:
    """The coins, or why they can't be used."""
    saved = load_live_watchlist(engine, exchange, live_scope(now))
    if saved is None:
        return "no watchlist"
    as_of, symbols = saved
    if now - as_of > timedelta(hours=config.freshness.watchlist_max_age_hours):
        return "the watchlist is old"
    return symbols


def btc_symbol(symbols: Sequence[str]) -> str:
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
        found = scan_coin(
            coins[symbol], btc_table, symbol == btc, config, interest, source
        )
        _add(result, symbol, found)
    return result


def _add(result: ScanResult, symbol: str, found: list[Candidate] | str) -> None:
    if isinstance(found, str):
        result.skipped[symbol] = found
    else:
        result.candidates.extend(found)


def scan_coin(
    coin: CoinData,
    btc_table: pd.DataFrame,
    is_btc: bool,
    config: AppConfig,
    interest: OpenInterestHistory | None,
    source: str,
    variants: Mapping[str, str] | None = None,
) -> list[Candidate] | str:
    """One coin's setups, or why it wasn't scanned.

    `variants` gives the one variant to use for each strategy. Any strategy
    not listed is left out. None means every strategy and variant.
    """
    if why := _stale(coin, config):
        return why
    t = coin.end
    tables = compute_features(coin)
    regime = classify(
        tables["4h"],
        btc_table,
        tables["15m"].index,
        is_btc=is_btc,
        block_alt_longs=config.regime.block_alt_longs_in_btc_downtrend,
    )
    oi = interest.as_of(coin.symbol, t.to_pydatetime()) if interest else None
    past_atr, past_volume = _conditions(tables["15m"], t)
    found = []
    for strategy in STRATEGIES.values():
        for variant in strategy.variants:
            if variants is not None and variants.get(strategy.name) != variant.name:
                continue
            signals = find_signals(strategy, variant, SetupInput(tables, regime))
            if t not in signals.index:
                continue
            row = signals.loc[t]
            found.append(
                Candidate(
                    symbol=coin.symbol,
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
                    oi_status=oi.status if oi else "not used",
                    oi_until=oi.latest.timestamp if oi and oi.latest else None,
                    oi_source=oi.latest.source if oi and oi.latest else None,
                    timeframe=strategy.timeframe,
                    time_limit=strategy.time_stop.to_pytimedelta(),
                    atr=float(row["atr"]),
                    past_atr=past_atr,
                    past_volume=past_volume,
                )
            )
    return found


def _conditions(
    bars: pd.DataFrame, t: pd.Timestamp
) -> tuple[float | None, float | None]:
    """`past_atr` and `past_volume` at t, as the backtester's market has them."""
    recent = bars.loc[:t].iloc[-VOLUME_BARS:]
    typical = (recent["high"] + recent["low"] + recent["close"]) / 3
    volume = (typical * recent["volume"]).dropna()
    median = float(volume.median()) if len(volume) >= MIN_VOLUME_BARS else math.nan
    atr = float(bars.at[t, "atr14"] / bars.at[t, "close"])
    return (
        atr if math.isfinite(atr) else None,
        median if math.isfinite(median) else None,
    )


def _latest_funding(coin: CoinData) -> pd.Timestamp | None:
    """The newest settlement the features could use, after their 1-minute lag."""
    settled = coin.funding.rates.index
    settled = settled[settled <= coin.end - FUNDING_LAG]
    return settled[-1] if len(settled) else None


def latest_candle_is_missing(coin: CoinData) -> bool:
    return coin.end not in coin.candles.index + BAR


def _stale(coin: CoinData, config: AppConfig) -> str | None:
    if latest_candle_is_missing(coin):
        return "the latest candle is missing"
    latest = _latest_funding(coin)
    if latest is None:
        return "no funding data"
    if coin.end - latest > pd.Timedelta(hours=config.freshness.funding_max_age_hours):
        return "funding is old"
    return None
