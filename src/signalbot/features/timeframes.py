"""Build bars indexed by when they became known: their close time.

A bar that closes at t is known at t. Everything after this step uses that
time, so the open times used in storage can't leak a bar that's still forming.
"""

import numpy as np
import pandas as pd

BAR = pd.Timedelta(minutes=15)
STEPS = {
    "15m": BAR,
    "30m": pd.Timedelta(minutes=30),
    "1h": pd.Timedelta(hours=1),
    "4h": pd.Timedelta(hours=4),
}
COLUMNS = ["open", "high", "low", "close", "volume"]


def known_bars(candles: pd.DataFrame, end: pd.Timestamp) -> pd.DataFrame:
    """15m bars by close time, up to `end`. A missing bar is a row of NaN.

    `candles` is indexed by open time. Any that close after `end` are left out.
    """
    if not candles.index.is_monotonic_increasing or not candles.index.is_unique:
        raise ValueError("candles must be in time order, without duplicates")
    if (candles.index != candles.index.floor(BAR)).any():
        raise ValueError("candles must be on 15-minute boundaries")
    closes = candles.index + BAR
    closed = closes <= end
    bars = candles.loc[closed, COLUMNS].astype(float).set_axis(closes[closed])
    if bars.empty:
        return bars
    return bars.reindex(pd.date_range(bars.index[0], end.floor(BAR), freq=BAR))


def combine_bars(bars: pd.DataFrame, source: str, target: str, end: pd.Timestamp) -> pd.DataFrame:
    """Combine bars into a larger timeframe, aligned to UTC.

    Every smaller bar is needed. Otherwise, the combined bar is a row of NaN.
    """
    source_step, target_step = STEPS[source], STEPS[target]
    needed = target_step // source_step
    complete = bars.dropna()
    if complete.empty:
        return complete
    # A bar's close time rounds up to the larger bar's close time.
    groups = complete.groupby(complete.index.ceil(target_step))
    combined = groups.agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    combined = combined[(groups.size() == needed) & (combined.index <= end)]
    first = complete.index[0].ceil(target_step)
    if first > end:
        return combined
    return combined.reindex(pd.date_range(first, end.floor(target_step), freq=target_step))


def build_bars(candles: pd.DataFrame, end: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """Every timeframe, all from the same 15m candles. 4h is built from 1h."""
    bars = {"15m": known_bars(candles, end)}
    bars["30m"] = combine_bars(bars["15m"], "15m", "30m", end)
    bars["1h"] = combine_bars(bars["15m"], "15m", "1h", end)
    bars["4h"] = combine_bars(bars["1h"], "1h", "4h", end)
    return bars


def latest_known(values: pd.DataFrame, times: pd.DatetimeIndex, timeframe: str) -> pd.DataFrame:
    """The newest row known at each time.

    If the newest completed bar is missing, the result is NaN. An older bar is
    never used in its place.
    """
    wanted = times.floor(STEPS[timeframe])
    positions = values.index.get_indexer(wanted)
    if not len(values):
        return pd.DataFrame(np.nan, index=times, columns=values.columns)
    taken = values.iloc[np.maximum(positions, 0)].set_axis(times)
    taken.loc[positions < 0] = np.nan
    return taken
