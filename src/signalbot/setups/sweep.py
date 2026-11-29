"""Setup C: failed breakout. Written for longs; shorts use flipped prices.

Price goes just below an earlier swing low, then closes back above it.

A level is unbroken only if price hasn't gone below it at all since the swing.
Depth uses the ATR from before the move, so the move can't loosen its own limit.
"""

from dataclasses import dataclass
from functools import partial

import numpy as np
import pandas as pd

from signalbot.features.timeframes import STEPS
from signalbot.setups.base import Finder, Found, Side, stop_is_valid

MIN_AGE_BARS = 12
MAX_AGE = pd.Timedelta(days=5)
MIN_DEPTH_ATR = 0.1
MAX_DEPTH_ATR = 1.0
STOP_ATR = 0.25

# How many bars price has to close back above the level. The bar that first goes
# below it is the first one.
RULES = {"same-bar": 1, "within-3": 3}


@dataclass(frozen=True)
class _Level:
    price: float
    confirmed: int  # the bar that confirmed the swing


@dataclass
class _Sweep:
    level: float
    atr: float  # from the bar before the move
    first: int
    lowest: float


def sweep_finder(timeframe: str) -> Finder:
    return partial(_find, timeframe)


def _find(timeframe: str, side: Side, rule: str) -> Found:
    if rule not in RULES:
        raise ValueError(f"unknown rule: {rule!r}")
    recover_bars = RULES[rule]
    max_age_bars = int(MAX_AGE / STEPS[timeframe])
    low, close = side.price(timeframe, "low"), side.price(timeframe, "close")
    atr = side.plain(timeframe, "atr14")
    new_level = side.price(timeframe, "swing_low_new")
    rows = side.times.get_indexer(side.tables[timeframe].index)

    found: Found = []
    levels: list[_Level] = []  # unbroken, oldest first
    sweep: _Sweep | None = None
    for bar in range(len(close)):
        if not np.isfinite([low[bar], close[bar]]).all():
            levels, sweep = [], None  # any level could have been broken
            continue

        if sweep is None:
            sweep = _start(levels, low, atr, bar, max_age_bars)
        else:
            sweep.lowest = min(sweep.lowest, low[bar])

        if sweep is not None:
            depth = (sweep.level - sweep.lowest) / sweep.atr
            if depth > MAX_DEPTH_ATR:
                sweep = None
            else:
                if depth >= MIN_DEPTH_ATR and close[bar] > sweep.level:
                    row = int(rows[bar])
                    stop = sweep.lowest - STOP_ATR * atr[bar]
                    allowed = row >= 0 and side.allowed[row]
                    if allowed and stop_is_valid(close[bar], stop, atr[bar]):
                        found.append((row, float(stop), float(atr[bar])))
                        sweep = None
                # If a signal is blocked, a later bar can still give one.
                if sweep is not None and bar - sweep.first + 1 >= recover_bars:
                    sweep = None

        levels = [
            level
            for level in levels
            if low[bar] >= level.price and bar - level.confirmed < max_age_bars
        ]
        if np.isfinite(new_level[bar]):
            levels.append(_Level(float(new_level[bar]), bar))
    return found


def _start(
    levels: list[_Level], low: np.ndarray, atr: np.ndarray, bar: int, max_age_bars: int
) -> _Sweep | None:
    """Start if price goes below the latest unbroken level that's old enough."""
    latest = next(
        (
            level
            for level in reversed(levels)
            if MIN_AGE_BARS <= bar - level.confirmed <= max_age_bars
        ),
        None,
    )
    if latest is None or not low[bar] < latest.price or not atr[bar - 1] > 0:
        return None
    return _Sweep(latest.price, float(atr[bar - 1]), bar, float(low[bar]))
