"""T6: a 6h trend portfolio, fixed in docs/live-observation-plan.md. Never calculates returns.

Every Monday at 00:00 UTC: long the 5 coins with the highest 30-day momentum
above 0, and short the 3 with the lowest below 0, from watchlist ranks 1-20.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from signalbot.config import AppConfig
from signalbot.features.indicators import atr
from signalbot.features.library import CoinData
from signalbot.features.timeframes import BAR, known_bars
from signalbot.marketdata.candles import load_candles
from signalbot.marketdata.funding import load_funding
from signalbot.marketdata.scope import live_scope
from signalbot.scanner.live_scan import Ranked
from signalbot.scanner.scan import Candidate, ScanResult, _conditions, _latest_funding, _stale

NAME = "T6"
VARIANT = "30d-2.5atr-top20"
SIX_HOURS = pd.Timedelta(hours=6)
LOOKBACK_BARS = 120  # 30 days of 6h bars
ATR_BARS = 14
STOP_ATR = 2.5
TOP = 20
LONGS, SHORTS = 5, 3
LONG_SHARE, SHORT_SHARE = 0.7, 0.3
# Fixed before observation: ATR is calculated from this much history, so its
# value doesn't depend on how much data happens to be saved.
HISTORY = timedelta(days=60)
BARS_PER_SIX_HOURS = SIX_HOURS // BAR


def is_rebalance(t: pd.Timestamp | datetime) -> bool:
    """Monday at 00:00 UTC."""
    t = pd.Timestamp(t)
    return t.weekday() == 0 and t == t.floor("1D")


def six_hour_bars(candles: pd.DataFrame, end: pd.Timestamp) -> pd.DataFrame:
    """6h bars by close time (00, 06, 12 and 18 UTC). All 24 15m candles are needed.

    A bar with any missing candle is a row of NaN, so it can't be used.
    """
    bars = known_bars(candles, end)
    if bars.empty:
        return bars
    groups = bars.groupby(bars.index.ceil(SIX_HOURS))
    combined = groups.agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    complete = groups["close"].count() == BARS_PER_SIX_HOURS
    combined = combined.where(complete)
    first = bars.index[0].ceil(SIX_HOURS)
    return combined.reindex(pd.date_range(first, end.floor(SIX_HOURS), freq=SIX_HOURS))


@dataclass(frozen=True)
class Score:
    symbol: str
    rank: int
    momentum: float
    close: float
    atr: float


def score(coin: CoinData, rank: int) -> Score | str:
    """The coin's momentum and ATR at its last 6h close, or why it can't be used."""
    bars = six_hour_bars(coin.candles, coin.end)
    if bars.empty or bars.index[-1] != coin.end:
        return "the latest 6h bar is missing"
    close = bars["close"]
    momentum = close.iloc[-1] / close.shift(LOOKBACK_BARS).iloc[-1] - 1
    value = atr(bars, ATR_BARS).iloc[-1]
    if not (pd.notna(momentum) and pd.notna(value) and value > 0):
        return "not enough complete 6h bars"
    if not bars["volume"].iloc[-1] > 0:
        return "no trading in the latest bar"
    return Score(coin.symbol, rank, float(momentum), float(close.iloc[-1]), float(value))


def choose(scores: list[Score]) -> list[tuple[Score, int, float]]:
    """Each pick, its direction and its weight. Ties go to the better rank."""
    longs = sorted(
        (item for item in scores if item.momentum > 0), key=lambda i: (-i.momentum, i.rank)
    )[:LONGS]
    shorts = sorted(
        (item for item in scores if item.momentum < 0), key=lambda i: (i.momentum, i.rank)
    )[:SHORTS]
    picks = [(item, 1, LONG_SHARE / len(longs)) for item in longs]
    picks += [(item, -1, SHORT_SHARE / len(shorts)) for item in shorts]
    return picks


def scan_t6(
    load: Callable[[str], CoinData], ranked: Ranked, config: AppConfig, source: str
) -> ScanResult:
    """The picks at a rebalance. An empty result at any other time."""
    found: list[tuple[Score, CoinData, pd.DataFrame]] = []
    result: ScanResult | None = None
    for symbol, rank in ranked:
        if rank is None or rank > TOP:
            continue
        coin = load(symbol)
        if result is None:
            result = ScanResult(coin.end.to_pydatetime())
            if not is_rebalance(coin.end):
                return result
        if coin.end.to_pydatetime() != result.decision_time:
            raise ValueError("every coin must use the same decision time")
        why = _stale(coin, config)
        scored = why or score(coin, rank)
        if isinstance(scored, str):
            result.skipped[symbol] = scored
            continue
        fifteen = known_bars(coin.candles, coin.end)
        fifteen["atr14"] = atr(fifteen)
        found.append((scored, coin, fifteen))
    if result is None:
        return ScanResult(datetime.min, skipped={"all": "no ranked coins"})

    details = {item.symbol: (coin, fifteen) for item, coin, fifteen in found}
    for item, direction, weight in choose([item for item, _, _ in found]):
        coin, fifteen = details[item.symbol]
        past_atr, past_volume = _conditions(fifteen, coin.end)
        t = coin.end.to_pydatetime()
        result.candidates.append(
            Candidate(
                symbol=item.symbol,
                strategy=NAME,
                variant=VARIANT,
                direction="long" if direction > 0 else "short",
                price=item.close,
                stop=item.close - direction * STOP_ATR * item.atr,
                target_r=None,
                regime=0,
                decision_time=t,
                candles_until=t,
                candles_source=source,
                funding_until=_latest_funding(coin).to_pydatetime(),
                funding_source=source,
                oi_status="not used",
                oi_until=None,
                oi_source=None,
                timeframe="6h",
                time_limit=None,
                atr=item.atr,
                past_atr=past_atr,
                past_volume=past_volume,
                weight=weight,
                rank=item.rank,
                score=item.momentum,
            )
        )
    return result


def scan_t6_live(  # noqa: ANN201
    engine, config: AppConfig, exchange: str, now: datetime, ranked: Ranked  # noqa: ANN001
) -> ScanResult:
    """`now` must be exchange time. Loads only the history T6 needs."""
    scope = live_scope(now)
    decision_time = pd.Timestamp(now).floor(BAR)
    if not is_rebalance(decision_time):
        return ScanResult(decision_time.to_pydatetime())
    start = (decision_time - HISTORY).to_pydatetime()

    def load(symbol: str) -> CoinData:
        candles = load_candles(engine, exchange, [symbol], "15m", scope, start)[symbol]
        funding = load_funding(engine, exchange, [symbol], scope)[symbol]
        return CoinData(symbol, candles, decision_time, funding)

    return scan_t6(load, ranked, config, f"{exchange}:rest")
