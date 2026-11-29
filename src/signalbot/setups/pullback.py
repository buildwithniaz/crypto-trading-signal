"""Setup A: trend pullback. Written for longs; shorts use flipped prices.

A pullback can start only after a 1h close at least 1 ATR above the anchor. It
starts with the first touch, and ends with the next such close. Each pullback
gives at most one signal.
"""

import numpy as np

from signalbot.features.timeframes import STEPS
from signalbot.setups.base import Found, Side, stop_is_valid

TOUCH_ATR = 0.1
BREACH_ATR = 0.5
RESET_ATR = 1.0
STOP_ATR = 0.25
RECENT_BARS = 3
TRIGGER_BARS = 4
TRIGGER_HIGHS = 3
BARS_PER_HOUR = 4

ANCHORS = ("ema20", "ema50", "vwap")


def find_pullbacks(side: Side, rule: str) -> Found:
    hours = side.tables["1h"].index
    if not len(hours):
        return []
    hour_close, hour_low = side.price("1h", "close"), side.price("1h", "low")
    atr = side.plain("1h", "atr14")
    anchor = _anchor(side, rule)

    open_, high = side.price("15m", "open"), side.price("15m", "high")
    low, close = side.price("15m", "low"), side.price("15m", "close")
    # Each 1h bar's close time, as a row in the 15m table.
    hour_rows = side.times.get_indexer(hours)
    row_hours = hours.get_indexer(side.times.floor(STEPS["1h"]))

    known = np.isfinite(hour_close) & np.isfinite(hour_low) & np.isfinite(atr) & np.isfinite(anchor)
    touched = known & (hour_low <= anchor + TOUCH_ATR * atr)
    breached = known & (hour_close < anchor - BREACH_ATR * atr)
    reset = known & (hour_close >= anchor + RESET_ATR * atr)

    found: Found = []
    armed = False  # price has moved away, so a pullback can start
    active = False
    used = False
    lowest = np.inf  # since the first touch bar opened
    last_touch = -1  # row of the latest touch's close
    for row in range(len(side.times)):
        hour = row_hours[row]
        closes_hour = hour >= 0 and hour_rows[hour] == row
        if active:
            lowest = min(lowest, low[row])  # NaN is handled by the checks below
        if closes_hour:
            if not known[hour]:
                armed = active = False
            elif reset[hour]:
                armed, active = True, False
            elif touched[hour]:
                if armed:
                    armed, active, used = False, True, False
                    lowest = hour_low[hour]
                last_touch = row if active else last_touch
        if not active or used or not side.allowed[row]:
            continue
        # The bar that closes with the touch doesn't count.
        if not 1 <= row - last_touch <= TRIGGER_BARS:
            continue
        recent = slice(hour - RECENT_BARS + 1, hour + 1)
        if hour < RECENT_BARS - 1 or not known[recent].all():
            continue
        if not touched[recent].any() or breached[recent].any():
            continue
        previous = high[row - TRIGGER_HIGHS : row]
        # A missing bar makes the maximum NaN, so the comparison is false.
        if not (close[row] > open_[row] and close[row] > previous.max()):
            continue
        stop = lowest - STOP_ATR * atr[hour]
        if stop_is_valid(close[row], stop, atr[hour]):
            found.append((row, float(stop), float(atr[hour])))
            used = True
    return found


def _anchor(side: Side, rule: str) -> np.ndarray:
    """The anchor at each 1h close."""
    if rule not in ANCHORS:
        raise ValueError(f"unknown anchor: {rule!r}")
    if rule != "vwap":
        return side.price("1h", rule)
    # Longs use VWAP from the latest swing low. Flipping makes that the high for shorts.
    rows = side.times.get_indexer(side.tables["1h"].index)
    values = side.price("15m", "vwap_from_low")
    return np.where(rows >= 0, values[np.maximum(rows, 0)], np.nan)
