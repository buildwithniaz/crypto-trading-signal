"""VWAP estimates from 15m typical prices, (high + low + close) / 3."""

import numpy as np
import pandas as pd

from signalbot.features.structure import EPOCH
from signalbot.features.timeframes import BAR


def session_vwap(bars: pd.DataFrame) -> pd.Series:
    """Restarts at 00:00 UTC. The bar that closes at 00:00 belongs to the old day."""
    day = (bars.index - BAR).floor("1D")
    value = (_typical(bars) * bars["volume"]).groupby(day).cumsum()
    volume = bars["volume"].groupby(day).cumsum()
    return (value / volume).where((volume > 0) & bars["close"].notna())


def anchored_vwap(bars: pd.DataFrame, anchor_open: pd.Series) -> pd.Series:
    """VWAP since the anchor bar opened.

    `anchor_open` is in seconds since 1970, as known at each 15m bar. The
    result is NaN if there's no anchor, or if the bars don't go back that far.
    """
    if bars.empty:
        return pd.Series(dtype=float, index=bars.index)
    value = (_typical(bars) * bars["volume"]).fillna(0).cumsum().to_numpy()
    volume = bars["volume"].fillna(0).cumsum().to_numpy()
    missing = bars["close"].isna().cumsum().to_numpy()

    anchors = anchor_open.to_numpy(float)
    known = np.isfinite(anchors)
    first_open = (bars.index[0] - BAR - EPOCH) / pd.Timedelta(seconds=1)
    # The last bar before the anchor, or -1 if the anchor is the first bar.
    before = np.full(len(bars), -2)
    before[known] = ((anchors[known] - first_open) / BAR.total_seconds()).astype(int) - 1
    valid = known & (before >= -1) & (before < np.arange(len(bars)))

    result = np.full(len(bars), np.nan)
    rows = np.flatnonzero(valid)
    starts = before[rows]
    earlier = starts >= 0
    start_value = np.where(earlier, value[np.maximum(starts, 0)], 0.0)
    start_volume = np.where(earlier, volume[np.maximum(starts, 0)], 0.0)
    start_missing = np.where(earlier, missing[np.maximum(starts, 0)], 0)
    traded = volume[rows] - start_volume
    # A missing bar would change the average without any sign, so give no value.
    good = (traded > 0) & (missing[rows] == start_missing)
    result[rows[good]] = (value[rows] - start_value)[good] / traded[good]
    return pd.Series(result, index=bars.index)


def _typical(bars: pd.DataFrame) -> pd.Series:
    return (bars["high"] + bars["low"] + bars["close"]) / 3
