"""Shared by the candle, funding and open interest collectors."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from signalbot.config import CollectionConfig
from signalbot.db.repository import MissingRange, Repository, Row, Series, WriteResult
from signalbot.exchange.client import PublicExchange
from signalbot.timeutils import ceil_time


@dataclass
class Totals:
    """Everything saved in a run, including by series that later failed."""

    written: WriteResult = WriteResult()


@dataclass(frozen=True)
class Job:
    """What one collection run should do."""

    exchange: PublicExchange
    repo: Repository
    config: CollectionConfig
    run_id: uuid.UUID
    now: datetime  # exchange time, taken once at the start of the run
    # True: check the whole history. False: only continue from the newest row.
    full: bool
    # Where history should start. None: keep each series' existing start.
    history_start: datetime | None = None
    retry_unavailable: bool = False
    totals: Totals = field(default_factory=Totals)

    def save(self, series: Series, rows: Sequence[Row]) -> WriteResult:
        written = self.repo.write(series, rows)
        self.totals.written += written
        return written


@dataclass(frozen=True)
class SeriesResult:
    written: WriteResult = WriteResult()
    missing: int = 0
    unavailable: int = 0


def expected_start(
    job: Job, series: Series, step: timedelta, *, available: timedelta | None = None
) -> datetime:
    """First expected reading: never before the coin was listed.

    available is how far back the source goes, if it has a limit.
    """
    existing = job.repo.coverage_start(series)
    if existing is not None and job.history_start is None:
        return existing
    start = job.history_start or job.now - timedelta(days=job.config.history_days)
    if available is not None:
        start = max(start, job.now - available)
    listed_at = job.repo.listed_at(series.exchange, series.symbol)
    if listed_at is not None:
        start = max(start, listed_at)
    return job.repo.extend_coverage(series, ceil_time(start, step))


def ranges_to_fetch(
    job: Job, series: Series, missing: list[MissingRange]
) -> list[MissingRange]:
    """Skip gaps already confirmed as unavailable, unless asked to retry them."""
    if job.retry_unavailable:
        return missing
    unavailable = set(job.repo.unavailable_ranges(series))
    return [gap for gap in missing if gap not in unavailable]


def record_gaps(job: Job, series: Series, missing: list[MissingRange]) -> SeriesResult:
    """Call only after every request for the series succeeded."""
    job.repo.reconcile_gaps(
        series,
        missing,
        attempted_run=job.run_id,
        attempts_before_unavailable=job.config.gap_attempts_before_unavailable,
    )
    unavailable = sum(gap.missing for gap in job.repo.unavailable_ranges(series))
    return SeriesResult(
        missing=sum(gap.missing for gap in missing) - unavailable, unavailable=unavailable
    )
