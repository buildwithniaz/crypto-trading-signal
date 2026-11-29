"""Funding features, from actual settlements only."""

import numpy as np
import pandas as pd

from signalbot.marketdata.funding import FundingHistory

# Settlements can be stamped up to 26 ms past the hour, or exactly on it. This
# lag treats both the same: neither is known at the hour itself.
LAG = pd.Timedelta(minutes=1)
OVERDUE = pd.Timedelta(minutes=5)
EIGHT_HOURS = pd.Timedelta(hours=8)
RANK_WINDOW = pd.Timedelta(days=90)
MIN_RANK_VALUES = 90


def funding_features(history: FundingHistory, times: pd.DatetimeIndex) -> pd.DataFrame:
    """As known at each time:

    - `funding_8h`: the latest rate, converted to 8 hours using the actual
      time since the settlement before it
    - `funding_above` and `funding_below`: the share of the previous 90 days'
      rates that it's above or below. Equal rates count as neither.

    All are NaN when a settlement is overdue or the interval crosses a recorded
    gap. Otherwise, an old rate could stand in for the missing one.
    """
    columns = ["funding_8h", "funding_above", "funding_below"]
    result = pd.DataFrame(np.nan, index=times, columns=columns)
    rates = history.rates
    if len(rates) < 2 or not len(times):
        return result

    settled = rates.index
    interval = pd.Series(settled, index=settled).diff().dt.round("1min")
    crosses_gap = np.zeros(len(settled), dtype=bool)
    for start, end in history.gaps:
        # Compare each (previous, current] pair with the gap.
        crosses_gap[1:] |= np.asarray((settled[:-1] <= end) & (settled[1:] >= start))
    eight_hour = (rates * (EIGHT_HOURS / interval)).where(~crosses_gap)
    by_settlement = pd.DataFrame(
        {"funding_8h": eight_hour, **_shares(eight_hour)}, columns=columns
    ).to_numpy()

    latest = settled.searchsorted(times - LAG, side="right") - 1
    found = latest >= 1  # the first settlement has no interval
    rows = np.maximum(latest, 0)
    age = times - settled[rows]
    due = pd.TimedeltaIndex(interval.iloc[rows]) + OVERDUE
    current = found & np.asarray(age <= due)
    result.loc[current] = by_settlement[rows[current]]
    return result


def _shares(values: pd.Series) -> dict[str, np.ndarray]:
    numbers = values.to_numpy()
    above = np.full(len(values), np.nan)
    below = np.full(len(values), np.nan)
    first = values.index.searchsorted(values.index - RANK_WINDOW)
    # The whole 90 days must be covered, not just part of it.
    covered = np.asarray(values.index - values.index[0] >= RANK_WINDOW)
    for i in np.flatnonzero(covered & np.isfinite(numbers)):
        previous = numbers[first[i] : i]
        previous = previous[np.isfinite(previous)]
        if len(previous) >= MIN_RANK_VALUES:
            above[i] = np.mean(previous < numbers[i])
            below[i] = np.mean(previous > numbers[i])
    return {"funding_above": above, "funding_below": below}
