"""Round 2's trade strategies: funding extremes (H1) and 4h trend following (H3).

The rules are in docs/phase-2-round-2-plan.md. They're kept apart from
`STRATEGIES`, so the live scanner and round 1's tests don't use them.

Written for longs; shorts use flipped prices.
"""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signalbot.features.timeframes import BAR
from signalbot.regime.classifier import Regime
from signalbot.setups.base import SHORT, Found, Side, Strategy, Variant

TIMEFRAME = "4h"
NO_TARGET = math.inf
REGIMES = frozenset({Regime.TREND_UP, Regime.TREND_DOWN, Regime.RANGE})

# H1
LEVEL_BARS = 6  # 24 hours
STALL_BARS = 3  # 12 hours
FUNDING_STOP_ATR = 3.0

# H3
TREND_HOLD = pd.Timedelta(days=20)


@dataclass(frozen=True)
class SlowVariant(Variant):
    """These trades have no target. `rule` decides the signals and includes the stop."""

    top: int  # the watchlist ranks it can trade, such as 10 for ranks 1-10
    stop_atr: float
    hold: pd.Timedelta
    trailing: bool


def slow_columns(variant: SlowVariant) -> dict[str, float]:
    """The signal columns that give each trade its variant's exit rules."""
    return {
        "stop_atr": variant.stop_atr,
        "hold_bars": float(variant.hold // BAR),
        "trail_atr": variant.stop_atr if variant.trailing else 0.0,
    }


def _variant(
    name: str, rule: str, top: int, stop_atr: float, hold: pd.Timedelta, *, trailing: bool
) -> SlowVariant:
    return SlowVariant(f"{name}-top{top}", rule, NO_TARGET, top, stop_atr, hold, trailing)


# --- H1: funding extremes ------------------------------------------------------------


def find_funding_extremes(side: Side, rule: str) -> Found:
    """Trade against the side that keeps paying, once price stops rewarding it.

    For a long, shorts are paying and price has stopped making new lows.
    """
    limit = 1 - int(rule.removesuffix("%")) / 100
    # A short trades against paying longs, and a long against paying shorts.
    rank = "funding_above" if side.direction == SHORT else "funding_below"
    low, close = side.price(TIMEFRAME, "low"), side.price(TIMEFRAME, "close")
    atr = side.plain(TIMEFRAME, "atr14")
    rows = side.times.get_indexer(side.tables[TIMEFRAME].index)
    rate, share = side.plain("15m", "funding_8h"), side.plain("15m", rank)

    found: Found = []
    level = math.nan  # the furthest price in the crowd's direction, if in an episode
    count = 0
    used = False
    for bar in range(len(close)):
        row = int(rows[bar])
        # Missing funding makes a comparison false, so it isn't extreme.
        extreme = row >= 0 and side.direction * rate[row] < 0 and share[row] >= limit
        if not extreme or not np.isfinite([low[bar], close[bar]]).all():
            level = math.nan
            continue
        if math.isnan(level):
            first = bar - LEVEL_BARS + 1
            # A missing bar gives NaN, so the episode can't start yet.
            level = float(low[first : bar + 1].min()) if first >= 0 else math.nan
            count, used = 0, False
            continue
        if low[bar] < level:
            level, count = float(low[bar]), 0
        else:
            count += 1
        if count >= STALL_BARS and not used and side.allowed[row] and atr[bar] > 0:
            stop = close[bar] - FUNDING_STOP_ATR * atr[bar]
            found.append((row, float(stop), float(atr[bar])))
            used = True
    return found


# --- H3: 4h trend following -------------------------------------------------------------


def find_trends(side: Side, rule: str) -> Found:
    """The first 4h close above the highest high of the previous bars."""
    bars, stop_atr = rule.split("-")
    close, atr = side.price(TIMEFRAME, "close"), side.plain(TIMEFRAME, "atr14")
    channel = side.price(TIMEFRAME, f"channel_high_{bars}")
    rows = side.times.get_indexer(side.tables[TIMEFRAME].index)
    found: Found = []
    for bar in range(1, len(close)):
        row = int(rows[bar])
        # A missing value makes a comparison false, so there's no signal.
        if not (close[bar] > channel[bar] and close[bar - 1] <= channel[bar - 1]):
            continue
        if row >= 0 and side.allowed[row] and atr[bar] > 0:
            stop = close[bar] - float(stop_atr) * atr[bar]
            found.append((row, float(stop), float(atr[bar])))
    return found


# --- variants, in their pre-registered order ----------------------------------------------

H1 = Strategy(
    name="H1",
    timeframe=TIMEFRAME,
    time_stop=pd.Timedelta(hours=72),  # the longest; each variant has its own
    long_regimes=REGIMES,
    short_regimes=REGIMES,
    variants=tuple(
        _variant(
            f"{percent}%-{hours}h", f"{percent}%", top, FUNDING_STOP_ATR,
            pd.Timedelta(hours=hours), trailing=False,
        )
        for percent in (5, 10)
        for hours in (24, 72)
        for top in (10, 20)
    ),
    find=find_funding_extremes,
)  # fmt: skip

H3 = Strategy(
    name="H3",
    timeframe=TIMEFRAME,
    time_stop=TREND_HOLD,
    long_regimes=REGIMES,
    short_regimes=REGIMES,
    variants=tuple(
        _variant(
            f"{bars}bar-{stop}atr", f"{bars}-{stop}", 10, float(stop), TREND_HOLD, trailing=True
        )
        for bars in (60, 120)
        for stop in (3, 5)
    ),
    find=find_trends,
)

SLOW_STRATEGIES: dict[str, Strategy] = {"H1": H1, "H3": H3}
