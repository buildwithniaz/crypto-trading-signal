"""Setup B: range breakout with high volume. Written for longs; shorts use flipped prices.

The range and its limits use the ATR from before the breakout. Otherwise, a
large breakout bar could loosen its own limits.
"""

from dataclasses import dataclass
from functools import partial

import numpy as np

from signalbot.setups.base import Finder, Found, Side, stop_is_valid

RANGE_BARS = 24
MAX_WIDTH_ATR = 5.0
BREAK_ATR = 0.1
MIN_RELATIVE_VOLUME = 1.5
RETEST_BARS = 6
RETEST_ATR = 0.1
CANCEL_ATR = 0.5
STOP_ATR = 0.25

RULES = ("immediate", "retest")


@dataclass(frozen=True)
class _Breakout:
    bar: int
    level: float  # the range high
    atr: float  # from the bar before the breakout


def breakout_finder(timeframe: str) -> Finder:
    return partial(_find, timeframe)


def _find(timeframe: str, side: Side, rule: str) -> Found:
    if rule not in RULES:
        raise ValueError(f"unknown rule: {rule!r}")
    high, low = side.price(timeframe, "high"), side.price(timeframe, "low")
    close, atr = side.price(timeframe, "close"), side.plain(timeframe, "atr14")
    volume = side.plain(timeframe, "relative_volume")
    rows = side.times.get_indexer(side.tables[timeframe].index)

    def signal(bar: int, lowest: float) -> tuple[int, float, float] | None:
        row = int(rows[bar])
        stop = lowest - STOP_ATR * atr[bar]
        if row < 0 or not side.allowed[row] or not stop_is_valid(close[bar], stop, atr[bar]):
            return None
        return row, float(stop), float(atr[bar])

    found: Found = []
    waiting: _Breakout | None = None
    for bar in range(RANGE_BARS, len(close)):
        if waiting is not None:
            if not np.isfinite([low[bar], close[bar], atr[bar]]).all():
                waiting = None  # a missing bar could have cancelled it
                continue
            if close[bar] < waiting.level - CANCEL_ATR * waiting.atr:
                waiting = None
                continue
            touched = low[bar] <= waiting.level + RETEST_ATR * waiting.atr
            if touched and close[bar] > waiting.level:
                # If it's blocked, a later bar can still give a signal.
                if (item := signal(bar, low[bar])) is not None:
                    found.append(item)
                    waiting = None
                    continue
            if bar - waiting.bar < RETEST_BARS:
                continue
            waiting = None  # out of time, but this bar can be a new breakout

        before = atr[bar - 1]
        top = high[bar - RANGE_BARS : bar].max()
        bottom = low[bar - RANGE_BARS : bar].min()
        # A missing value makes a comparison false, so there's no breakout.
        if not (
            before > 0
            and top - bottom <= MAX_WIDTH_ATR * before
            and close[bar] >= top + BREAK_ATR * before
            and volume[bar] >= MIN_RELATIVE_VOLUME
        ):
            continue
        if rule == "retest":
            waiting = _Breakout(bar, float(top), float(before))
        elif (item := signal(bar, low[bar])) is not None:
            found.append(item)
    return found
