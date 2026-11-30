"""The ONLY way features, the scanner and backtests may read open interest.

- Data comes from a filtered database view, using a login that can't read the
  original archive. Excluded and unclear days are removed.
- `as_of` returns only readings at or before t - 15 minutes. Callers can't
  change that or choose a source.
- The live check (oi_check.py) can block a coin. That only turns off OI
  conditions, so callers must still work without OI.
"""

import hashlib
import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

from signalbot.db.readonly import require_research_login
from signalbot.marketdata.candles import load_candles
from signalbot.marketdata.oi_check import CoinTimeline, run_checks
from signalbot.marketdata.scope import DataScope

log = logging.getLogger(__name__)

LAG = timedelta(minutes=15)
MAX_AGE = timedelta(minutes=60)
LOOKBACK = timedelta(hours=24)
# One day of matching readings is needed before API readings can follow the archive.
MIN_OVERLAP = 48
DAY = timedelta(days=1)
STATUS_CODES = {"ok": 0, "blocked": 1, "unavailable": 2}

VERIFIED = "binance-vision:metrics-verified"


@dataclass(frozen=True)
class OpenInterestReading:
    timestamp: datetime
    amount: float  # in the base asset
    value: float  # in the quote asset
    source: str


@dataclass(frozen=True)
class OpenInterestSnapshot:
    """What was known at the decision time. Empty unless the status is "ok"."""

    symbol: str
    decision_time: datetime
    status: Literal["ok", "blocked", "unavailable"]
    reason: str = ""
    readings: tuple[OpenInterestReading, ...] = ()

    @property
    def latest(self) -> OpenInterestReading | None:
        return self.readings[-1] if self.readings else None

    def change(self, period: timedelta) -> float | None:
        """Relative change in amount. None unless both exact readings are trusted."""
        if self.latest is None:
            return None
        wanted = self.latest.timestamp - period
        for reading in self.readings:
            if reading.timestamp == wanted:
                return self.latest.amount / reading.amount - 1
        return None


class OpenInterestHistory:
    """Checked readings, available only through `as_of`."""

    def __init__(
        self,
        readings: Mapping[str, pd.DataFrame],
        timelines: Mapping[str, CoinTimeline],
        end: datetime,
    ) -> None:
        self.__readings = readings
        self.__timelines = timelines
        self.end = end

    @property
    def symbols(self) -> frozenset[str]:
        return frozenset(self.__readings)

    @property
    def first(self) -> datetime:
        return min(f.index[0] for f in self.__readings.values()).to_pydatetime()

    @property
    def last(self) -> datetime:
        return max(f.index[-1] for f in self.__readings.values()).to_pydatetime()

    def fingerprint(self) -> str:
        """Changes if any reading, or when it can be used, changes. Shows no readings."""
        digest = hashlib.sha256()
        for symbol in sorted(self.__readings):
            timeline = self.__timelines[symbol]
            for part in (
                self.__readings[symbol].astype(str),
                timeline.states.to_frame("state"),
                timeline.trusted_from.astype(str).to_frame("trusted"),
            ):
                digest.update(f"{symbol}|{len(part)}|".encode())
                digest.update(pd.util.hash_pandas_object(part).to_numpy().tobytes())
        return digest.hexdigest()

    def as_of(self, symbol: str, t: datetime) -> OpenInterestSnapshot:
        if t.tzinfo is None:
            raise ValueError("the decision time must have a timezone")
        if t > self.end:
            raise ValueError(f"data was only loaded up to {self.end.isoformat()}")

        def none(status: Literal["blocked", "unavailable"], why: str) -> OpenInterestSnapshot:
            return OpenInterestSnapshot(symbol, t, status, why)

        frame = self.__readings.get(symbol)
        if frame is None:
            return none("unavailable", "no readings for this coin")
        cutoff = pd.Timestamp(t - LAG)
        timeline = self.__timelines[symbol]
        position = timeline.states.index.searchsorted(cutoff, side="right") - 1
        if position >= 0 and (why := timeline.states.iloc[position]):
            return none("blocked", str(why))
        stop = frame.index.searchsorted(cutoff, side="right")
        if stop == 0:
            return none("unavailable", "no readings yet")
        if t - frame.index[stop - 1] > MAX_AGE:
            return none("unavailable", "the latest reading is too old")

        first = frame.index.searchsorted(frame.index[stop - 1] - LOOKBACK)
        window = frame.iloc[first:stop]
        # A reading accepted after a block wasn't usable before then.
        trusted = window[(timeline.trusted_from.iloc[first:stop] <= cutoff).to_numpy()]
        return OpenInterestSnapshot(
            symbol,
            t,
            "ok",
            readings=tuple(
                OpenInterestReading(
                    row.Index.to_pydatetime(), float(row.amount), float(row.value), row.source
                )
                for row in trusted.itertuples()
            ),
        )

    def changes(
        self, symbol: str, times: pd.DatetimeIndex, period: timedelta
    ) -> tuple[np.ndarray, np.ndarray]:
        """`as_of(t).change(period)` for many times at once, with the same rules.

        Returns the changes (NaN if unavailable) and status codes from STATUS_CODES.
        """
        if len(times) and times.max() > self.end:
            raise ValueError(f"data was only loaded up to {self.end.isoformat()}")
        change = np.full(len(times), np.nan)
        status = np.full(len(times), STATUS_CODES["unavailable"])
        frame = self.__readings.get(symbol)
        if frame is None or not len(times):
            return change, status
        timeline = self.__timelines[symbol]
        cutoffs = times - LAG
        index = frame.index
        amount = frame["amount"].to_numpy(float)
        # Never-trusted readings get a time later than any cutoff.
        never = pd.Timestamp.max.tz_localize("UTC").as_unit("us")
        trusted = pd.DatetimeIndex(timeline.trusted_from.fillna(never))

        latest = index.searchsorted(cutoffs, side="right") - 1
        found = latest >= 0
        fresh = found & np.asarray(times - index[np.maximum(latest, 0)] <= MAX_AGE)
        state = timeline.states.index.searchsorted(cutoffs, side="right") - 1
        is_blocked = (timeline.states != "").to_numpy()
        blocked = (state >= 0) & is_blocked[np.maximum(state, 0)]
        ok = fresh & ~blocked
        status[ok] = STATUS_CODES["ok"]
        status[blocked] = STATUS_CODES["blocked"]

        earlier = index.get_indexer(index[np.maximum(latest, 0)] - period)
        usable = (
            ok
            & (earlier >= 0)
            & np.asarray(trusted[np.maximum(latest, 0)] <= cutoffs)
            & np.asarray(trusted[np.maximum(earlier, 0)] <= cutoffs)
        )
        change[usable] = amount[latest[usable]] / amount[earlier[usable]] - 1
        return change, status


class OpenInterestReader:
    def __init__(self, engine: Engine, exchange: str, excluded_days: Collection[date]) -> None:
        """`excluded_days` are applied as well as the database's own list."""
        require_research_login(engine)
        self._engine = engine
        self._exchange = exchange
        self._excluded = frozenset(excluded_days)

    def load(self, scope: DataScope) -> OpenInterestHistory:
        """Load everything usable for decisions up to the scope's end.

        This always loads every coin from the start of its history. The
        cross-coin check needs them all, and starting later could change
        whether a coin is blocked.
        """
        end = scope.end
        query = text(
            """
            SELECT symbol, "timestamp", source, amount, value
            FROM research.usable_open_interest
            WHERE exchange = :exchange AND "timestamp" <= :cutoff
            ORDER BY symbol, "timestamp"
            """
        )
        with self._engine.connect() as connection:
            rows = connection.execute(
                query, {"exchange": self._exchange, "cutoff": end - LAG}
            ).all()
        frame = pd.DataFrame(rows, columns=["symbol", "timestamp", "source", "amount", "value"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        frame = frame[~self._on_excluded_day(frame["timestamp"])]

        readings = {
            str(symbol): combine_sources(group.drop(columns="symbol").set_index("timestamp"))
            for symbol, group in frame.groupby("symbol", sort=True)
        }
        readings = {symbol: combined for symbol, combined in readings.items() if len(combined)}
        candles = load_candles(self._engine, self._exchange, list(readings), "15m", scope)
        timelines = run_checks(readings, candles)
        log.info("loaded open interest for %d coins up to %s", len(readings), end.isoformat())
        return OpenInterestHistory(readings, timelines, end)

    def _on_excluded_day(self, times: pd.Series) -> pd.Series:
        excluded = pd.Series(False, index=times.index)
        for day in self._excluded:
            start = datetime(day.year, day.month, day.day, tzinfo=UTC)
            # Up to and including the next 00:00, which may come from the bad day.
            excluded |= times.between(start, start + DAY)
        return excluded


def combine_sources(rows: pd.DataFrame) -> pd.DataFrame:
    """One series from verified archive and API readings, indexed by time.

    Every step uses only earlier readings, so later data can't change the past:
    - If both sources have a reading, they must match exactly. Otherwise,
      neither is used.
    - An API reading can be used alone only after 48 matches and no mismatches.
    """
    verified = rows[rows["source"] == VERIFIED]
    api = rows[rows["source"] != VERIFIED]
    times = verified.index.union(api.index)
    from_archive, from_api = verified.reindex(times), api.reindex(times)
    in_archive, in_api = times.isin(verified.index), times.isin(api.index)

    both = in_archive & in_api
    same = pd.Series(True, index=times)
    for column in ("amount", "value"):
        left, right = from_archive[column], from_api[column]
        same &= (left == right) | (left.isna() & right.isna())
    conflict = both & ~same.to_numpy()
    conflict_seen = conflict.cumsum() > 0
    matches = (both & ~conflict).cumsum()

    use_archive = in_archive & ~conflict
    use_api = in_api & ~in_archive & (matches >= MIN_OVERLAP) & ~conflict_seen
    if conflict.any():
        log.warning("open interest sources disagree %d time(s)", int(conflict.sum()))
    return pd.concat([from_archive[use_archive], from_api[use_api]]).sort_index()
