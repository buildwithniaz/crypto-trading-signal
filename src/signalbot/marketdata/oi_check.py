"""Live open interest check. Each result uses only data known at the time.

It runs through the readings in time order, in backtests and live. The result
for a reading at time r uses OI up to r and 15m candles closed by r + 15
minutes. The reader's 15-minute lag means all of that is known when r is used.

A block only turns off OI conditions. Signals still work without them.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

BAR = pd.Timedelta(minutes=15)
STEP = pd.Timedelta(minutes=30)

# Set before any strategy was tested. Never change these using trading results.
PRICE_TOLERANCE = 0.05
EXTREME_CHANGE = 0.05
EXTREME_MULTIPLE = 10.0
NORMAL_WINDOW = "7D"
MIN_HISTORY = 96  # changes needed (2 days) before a reading can be judged
MAD_TO_SIGMA = 1.4826
QUIET_VOLUME_SHARE = 0.5
ATR_PERIODS = 14
MAX_GAP = pd.Timedelta(hours=1)
MIN_COINS = 5
CLEAN_READINGS = 12  # 6 hours
SAME_LEVEL = 0.05

CROSS_COIN = "extreme changes on several coins at once"
GAP = "gap of more than an hour"
NO_HISTORY = "not enough history"


@dataclass(frozen=True)
class CoinTimeline:
    """One coin's results.

    `states` is indexed by reading time. It also has the times when several
    coins jumped together, even if this coin has no reading then. An empty
    reason means OI isn't blocked.

    `trusted_from` is when each reading became usable. NaT means never. A
    reading accepted after a block isn't usable for any earlier time.
    """

    states: pd.Series
    trusted_from: pd.Series


def run_checks(
    readings: Mapping[str, pd.DataFrame], candles: Mapping[str, pd.DataFrame]
) -> dict[str, CoinTimeline]:
    """Check every coin together.

    Readings have amount and value, indexed by time. Candles are 15m, indexed
    by open time. Both must be in time order, without duplicates.
    """
    assessed = {
        symbol: assess(frame, candles.get(symbol, _NO_CANDLES))
        for symbol, frame in readings.items()
    }
    counts: Counter[pd.Timestamp] = Counter()
    for frame in assessed.values():
        counts.update(frame.index[frame["extreme"]])
    shared = pd.DatetimeIndex(
        sorted(time for time, coins in counts.items() if coins >= MIN_COINS), tz="UTC"
    )
    return {symbol: _timeline(frame, shared) for symbol, frame in assessed.items()}


_NO_CANDLES = pd.DataFrame(
    {name: pd.Series(dtype=float) for name in ("open", "high", "low", "close", "volume")},
    index=pd.DatetimeIndex([], tz="UTC"),
)


def assess(readings: pd.DataFrame, candles: pd.DataFrame) -> pd.DataFrame:
    """Judge each reading alone: `problem` ("" if none), `usable` and `extreme`.

    Unusable readings have a wrong value or price. They're never trusted and
    never used to judge later readings.
    """
    times = readings.index
    amount = readings["amount"].astype(float)
    value = readings["value"].astype(float)
    result = pd.DataFrame({"amount": amount, "problem": ""}, index=times)
    result["extreme"] = False

    before, after = candles.reindex(times - BAR), candles.reindex(times)
    low = np.fmin(before["low"].to_numpy(float), after["low"].to_numpy(float))
    high = np.fmax(before["high"].to_numpy(float), after["high"].to_numpy(float))
    both = before["low"].notna().to_numpy() & after["low"].notna().to_numpy()
    valid = ((amount > 0) & (value > 0) & np.isfinite(amount) & np.isfinite(value)).to_numpy()
    price = (value / amount.where(amount > 0)).to_numpy()
    fits = (price >= low * (1 - PRICE_TOLERANCE)) & (price <= high * (1 + PRICE_TOLERANCE))
    # The first problem found is the one kept.
    result.loc[~valid, "problem"] = "missing, zero or negative value"
    result.loc[valid & ~both, "problem"] = "no candles to check the price"
    result.loc[valid & both & ~fits, "problem"] = "price doesn't match the candles"
    result["usable"] = valid & both & fits

    chain = result.index[result["usable"]]
    if len(chain):
        problem, extreme = _judge_changes(amount.loc[chain], candles)
        result.loc[chain, "problem"] = problem
        result.loc[chain, "extreme"] = extreme
    return result


def _judge_changes(amount: pd.Series, candles: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Compare each reading with the one before it."""
    times = amount.index
    previous_time = pd.Series(times, index=times).shift(1)
    previous = amount.shift(1)
    gap = pd.Series(times, index=times) - previous_time
    nearby = gap <= MAX_GAP
    size = (amount / previous - 1).abs().where(nearby)
    # The window ends before this reading, so a jump can't hide itself.
    moves = np.log(amount / previous).abs().where(nearby)
    normal = moves.rolling(NORMAL_WINDOW, closed="left", min_periods=MIN_HISTORY).median()
    normal = normal * MAD_TO_SIGMA

    market = _MarketPeriods(candles)
    starts = pd.DatetimeIndex(previous_time.where(nearby))
    volume = market.volume_between(starts, times)
    true_range = market.true_range_between(starts, times)
    atr = market.atr_at(starts)

    extreme = (size >= EXTREME_CHANGE) & (moves >= EXTREME_MULTIPLE * normal)
    change = (amount - previous).abs().to_numpy()
    impossible = change > volume
    quiet = (change > QUIET_VOLUME_SHARE * volume) & (true_range < atr)

    problem = pd.Series("", index=times, dtype=object)
    problem[extreme.to_numpy() & quiet] = "extreme change without enough volume or price movement"
    problem[impossible] = "change is larger than the volume traded"
    problem[~(np.isfinite(volume) & np.isfinite(true_range) & np.isfinite(atr))] = (
        "no candles to check the change"
    )
    problem[normal.isna()] = NO_HISTORY
    problem[~nearby] = GAP
    problem.iloc[0] = NO_HISTORY
    return problem, extreme


class _MarketPeriods:
    """Volume and price movement between readings, from 15m candles.

    A missing candle gives NaN, never a smaller total.
    """

    def __init__(self, candles: pd.DataFrame) -> None:
        if candles.empty:
            self.ends = pd.DatetimeIndex([], tz="UTC")
            return
        grid = pd.date_range(candles.index[0], candles.index[-1], freq=BAR)
        bars = candles.reindex(grid).astype(float)
        # Everything is indexed by when a bar closes.
        self.ends = grid + BAR
        high, low = bars["high"].set_axis(self.ends), bars["low"].set_axis(self.ends)
        volume = bars["volume"].set_axis(self.ends)
        self.close = bars["close"].set_axis(self.ends)
        self.volumes: dict[int, pd.Series] = {}
        self.ranges: dict[int, pd.Series] = {}
        # Readings are 30 or 60 minutes apart: 2 or 4 bars.
        for count in (2, 4):
            start_close = self.close.shift(count)
            top = high.rolling(count).max()
            bottom = low.rolling(count).min()
            self.volumes[count] = volume.rolling(count).sum()
            self.ranges[count] = pd.concat([top, start_close], axis=1).max(
                axis=1, skipna=False
            ) - pd.concat([bottom, start_close], axis=1).min(axis=1, skipna=False)
        half_hours = self.ends[self.ends == self.ends.floor(STEP)]
        self.atr = self.ranges[2].loc[half_hours].rolling(ATR_PERIODS).mean()

    def _pick(
        self, by_count: Mapping[int, pd.Series], starts: pd.DatetimeIndex, ends: pd.DatetimeIndex
    ) -> np.ndarray:
        result = np.full(len(ends), np.nan)
        for count, series in by_count.items():
            match = np.asarray(ends - starts == count * BAR)
            result[match] = series.reindex(ends[match]).to_numpy()
        return result

    def volume_between(self, starts: pd.DatetimeIndex, ends: pd.DatetimeIndex) -> np.ndarray:
        if self.ends.empty:
            return np.full(len(ends), np.nan)
        return self._pick(self.volumes, starts, ends)

    def true_range_between(self, starts: pd.DatetimeIndex, ends: pd.DatetimeIndex) -> np.ndarray:
        if self.ends.empty:
            return np.full(len(ends), np.nan)
        return self._pick(self.ranges, starts, ends)

    def atr_at(self, times: pd.DatetimeIndex) -> np.ndarray:
        """ATR before the change being judged, so the change can't raise it."""
        if self.ends.empty:
            return np.full(len(times), np.nan)
        return self.atr.reindex(times).to_numpy()


def _timeline(assessed: pd.DataFrame, shared: pd.DatetimeIndex) -> CoinTimeline:
    """Step through time, blocking after a problem and unblocking once it's confirmed."""
    times = assessed.index.union(shared)
    rows = assessed.reindex(times)
    has_reading = times.isin(assessed.index)
    is_shared = times.isin(shared)
    amounts = rows["amount"].to_numpy(float)
    problems = rows["problem"].to_numpy(object)
    usable = rows["usable"].eq(True).to_numpy()

    states = np.full(len(times), "", dtype=object)
    trusted_at = np.full(len(times), -1)  # position when trusted; -1 means never
    blocked = ""  # why, if blocked
    jumped = False  # blocked by possibly wrong data, not just a gap or short history
    anchor: float | None = None  # last trusted amount
    pending: list[int] = []  # usable readings waiting to be confirmed
    moved_away = False
    clean = 0
    last_reading: int | None = None

    for i in range(len(times)):
        problem = str(problems[i]) if has_reading[i] else ""
        if is_shared[i]:
            problem = problem or CROSS_COIN
        if problem:
            # Readings waiting from before this problem can no longer be confirmed.
            blocked, clean, pending, moved_away = problem, 0, [], False
            # Stays set until unblocked, so a later problem can't hide a jump.
            jumped = jumped or problem not in (GAP, NO_HISTORY)
        elif blocked:
            missed = last_reading is None or times[i] - times[last_reading] != STEP
            clean = 1 if missed else clean + 1

        if blocked and usable[i]:
            near = anchor is not None and abs(amounts[i] / anchor - 1) <= SAME_LEVEL
            if jumped and near and moved_away:
                # Back at the old level, so the readings in between were wrong.
                pending, moved_away = [], False
                clean = min(clean, 1)
            elif anchor is not None and not near:
                moved_away = True
            pending.append(i)
            if clean >= CLEAN_READINGS:
                trusted_at[pending] = i
                blocked, jumped, pending, moved_away, clean = "", False, [], False, 0
                anchor = amounts[i]
        elif not blocked and usable[i]:
            trusted_at[i] = i
            anchor = amounts[i]

        if has_reading[i]:
            last_reading = i
        states[i] = blocked

    trusted = pd.Series(pd.NaT, index=times, dtype=times.dtype)
    known = trusted_at >= 0
    trusted[known] = times[trusted_at[known]]
    return CoinTimeline(pd.Series(states, index=times), trusted.loc[assessed.index])
