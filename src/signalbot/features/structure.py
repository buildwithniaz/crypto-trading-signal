"""Swing points, market structure, and support/resistance.

A swing needs two later bars, so it appears only on the bar that confirms it.
It never appears on the swing bar itself.
"""

import numpy as np
import pandas as pd

CONFIRM_BARS = 2
ZONE_SWINGS = 5  # the latest swings used, for highs and for lows
ZONE_WIDTH_ATR = 0.5
EPOCH = pd.Timestamp("1970-01-01", tz="UTC")


def swings(bars: pd.DataFrame, step: pd.Timedelta) -> pd.DataFrame:
    """Confirmed swings, as known at each bar.

    - `*_new`: the swing's price, only on the bar that confirms it
    - `*` and `*_prev`: the latest confirmed swing and the one before it
    - `*_open`: when the swing bar opened, in seconds since 1970. Used as
      the starting point for anchored VWAP.
    - `*_confirmed`: when the swing was confirmed, in seconds since 1970
    """
    result = {}
    # Subtracting keeps the times exact for any timestamp resolution.
    seconds = pd.Series((bars.index - EPOCH) / pd.Timedelta(seconds=1), index=bars.index)
    for name, values in (("swing_high", -bars["high"]), ("swing_low", bars["low"])):
        middle = values.shift(CONFIRM_BARS)
        confirmed = pd.Series(True, index=bars.index)
        for distance in range(1, CONFIRM_BARS + 1):
            # If prices are equal, the first bar is the swing.
            confirmed &= middle < values.shift(CONFIRM_BARS + distance)
            confirmed &= middle <= values.shift(CONFIRM_BARS - distance)
        price = middle.abs().where(confirmed)
        events = price.dropna()
        result[f"{name}_new"] = price
        result[name] = price.ffill()
        result[f"{name}_prev"] = events.shift(1).reindex(bars.index).where(confirmed)
        # Fill only between confirmations, so it stays paired with the latest swing.
        result[f"{name}_prev"] = result[f"{name}_prev"].ffill()
        bar_open = seconds - (CONFIRM_BARS + 1) * step.total_seconds()
        result[f"{name}_open"] = bar_open.where(confirmed).ffill()
        result[f"{name}_confirmed"] = seconds.where(confirmed).ffill()
    return pd.DataFrame(result)


def market_structure(swing: pd.DataFrame) -> pd.DataFrame:
    """+1 for a higher high or low, -1 for a lower one, and 0 if equal.

    `structure` is +1 when both are higher, -1 when both are lower, and 0 if mixed.
    """
    highs = np.sign(swing["swing_high"] - swing["swing_high_prev"])
    lows = np.sign(swing["swing_low"] - swing["swing_low_prev"])
    both = pd.Series(0.0, index=swing.index)
    both[(highs > 0) & (lows > 0)] = 1.0
    both[(highs < 0) & (lows < 0)] = -1.0
    return pd.DataFrame(
        {
            "high_structure": highs,
            "low_structure": lows,
            "structure": both.where(highs.notna() & lows.notna()),
        }
    )


def zones(bars: pd.DataFrame, swing: pd.DataFrame, atr: pd.Series) -> pd.DataFrame:
    """The nearest support and resistance among recent confirmed swings.

    Each zone is 0.5 ATR wide, centered on a swing. `*_touches` counts the
    recent swings inside it, including the one at its center.
    """
    levels = []
    for name in ("swing_high_new", "swing_low_new"):
        events = swing[name].dropna()
        for age in range(ZONE_SWINGS):
            levels.append(events.shift(age).reindex(bars.index, method="ffill").to_numpy())
    grid = np.column_stack(levels)
    close = bars["close"].to_numpy()[:, None]
    half = (ZONE_WIDTH_ATR / 2 * atr).to_numpy()

    below = np.where(grid <= close, grid, -np.inf).max(axis=1)
    above = np.where(grid >= close, grid, np.inf).min(axis=1)
    ready = np.isfinite(half) & np.isfinite(close[:, 0])
    result = {}
    for name, level in (("support", below), ("resistance", above)):
        level = np.where(ready & np.isfinite(level), level, np.nan)
        with np.errstate(invalid="ignore"):
            inside = np.abs(grid - level[:, None]) <= half[:, None]
        result[name] = level
        result[f"{name}_touches"] = np.where(np.isnan(level), np.nan, inside.sum(axis=1))
    return pd.DataFrame(result, index=bars.index)
