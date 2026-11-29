"""Collect open interest. API and archive readings are stored as separate series."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from signalbot.collector.common import (
    Job,
    SeriesResult,
    expected_start,
    ranges_to_fetch,
    record_gaps,
)
from signalbot.collector.gaps import missing_ranges, pages
from signalbot.collector.oi_archive import (
    DAY,
    SOURCE,
    OpenInterestArchive,
    last_expected_day,
    parse_metrics,
)
from signalbot.collector.oi_verify import VERIFIED_SOURCE
from signalbot.concurrency import run_limited
from signalbot.db.repository import Repository, Row, Series, WriteResult
from signalbot.exchange.client import Market, OpenInterestData
from signalbot.timeutils import TIMEFRAMES, ceil_time, floor_time

log = logging.getLogger(__name__)

# One day of 30m readings. Fewer isn't enough to show that the sources agree.
MIN_OVERLAP = 48


async def sync_open_interest(job: Job, symbol: str, timeframe: str) -> SeriesResult:
    """Recent readings from the exchange API."""
    series = Series("open_interest", job.exchange.id, symbol, timeframe, job.exchange.source)
    capabilities = job.exchange.capabilities
    step = TIMEFRAMES[timeframe]
    first = expected_start(job, series, step, available=capabilities.oi_history)
    newest_possible = floor_time(job.now, step)
    # The newest reading may not be published yet, so don't count it as a gap.
    last = newest_possible - step

    # The API rejects requests for older data.
    oldest_possible = first
    if capabilities.oi_history is not None:
        oldest_possible = max(first, ceil_time(job.now - capabilities.oi_history, step))

    newest = job.repo.bounds(series)[1]
    start = oldest_possible
    if newest is not None:
        start = max(oldest_possible, newest - (job.config.refetch_candles - 1) * step)

    ranges = [(start, newest_possible)]
    if job.full:
        missing = missing_ranges(job.repo.timestamps(series, first, last), first, last, step)
        ranges += [
            (max(gap.start, oldest_possible), min(gap.end, start - step))
            for gap in ranges_to_fetch(job, series, missing)
        ]

    written = WriteResult()
    for range_start, range_end in ranges:
        for page_start, page_end in pages(range_start, range_end, step, capabilities.oi_page):
            readings = await job.exchange.open_interest(symbol, timeframe, page_start, page_end)
            written += job.save(series, _rows(series, readings, page_start))
    if not job.full:
        return SeriesResult(written=written)

    missing = missing_ranges(job.repo.timestamps(series, first, last), first, last, step)
    return replace(record_gaps(job, series, missing), written=written)


async def sync_archive(
    job: Job, archive: OpenInterestArchive, market: Market, timeframes: Sequence[str]
) -> SeriesResult:
    """Older readings from Binance's archive. One file covers every timeframe."""
    last_day = last_expected_day(job.now)
    expected: list[tuple[Series, datetime, datetime]] = []
    days: set[datetime] = set()
    for timeframe in timeframes:
        step = TIMEFRAMES[timeframe]
        series = Series("open_interest", job.exchange.id, market.symbol, timeframe, SOURCE)
        first = expected_start(job, series, step)
        last = last_day + DAY - step
        expected.append((series, first, last))
        missing = missing_ranges(job.repo.timestamps(series, first, last), first, last, step)
        for gap in ranges_to_fetch(job, series, missing):
            day = floor_time(gap.start, DAY)
            while day <= gap.end:
                days.add(day)
                day += DAY

    async def load(day: datetime) -> WriteResult:
        content = await archive.download(market.market_id, day)
        written = WriteResult()
        if content is None:
            log.info("run=%s no archive file for %s %s", job.run_id, market.symbol, day.date())
            return written
        for series, first, _ in expected:
            readings = parse_metrics(content, market.market_id, day, TIMEFRAMES[series.timeframe])
            written += job.save(
                series, _rows(series, [r for r in readings if r.timestamp >= first], day)
            )
        return written

    # Each day is saved as it arrives, so an interrupted run keeps its progress.
    total = WriteResult()
    errors: list[tuple[datetime, Exception]] = []
    for day, result in await run_limited(sorted(days), job.config.archive_concurrency, load):
        if isinstance(result, Exception):
            errors.append((day, result))
        else:
            total += result
    if errors:
        day, error = errors[0]
        raise RuntimeError(
            f"{len(errors)} of {len(days)} archive days failed; first was "
            f"{day.date()}: {type(error).__name__}: {error}"
        ) from error

    result = SeriesResult(written=total)
    for series, first, last in expected:
        step = TIMEFRAMES[series.timeframe]
        missing = missing_ranges(job.repo.timestamps(series, first, last), first, last, step)
        gaps = record_gaps(job, series, missing)
        result = replace(
            result,
            missing=result.missing + gaps.missing,
            unavailable=result.unavailable + gaps.unavailable,
        )
    return result


def _rows(series: Series, readings: Sequence[OpenInterestData], grid: datetime) -> list[Row]:
    step = TIMEFRAMES[series.timeframe]
    rows: list[Row] = []
    for reading in readings:
        values = [v for v in (reading.amount, reading.value) if v is not None]
        if (reading.timestamp - grid) % step or min(values) <= 0:
            # Left out, so it shows up as a gap.
            log.warning("%s: ignored invalid reading %s", series, reading)
            continue
        rows.append(
            {
                "exchange": series.exchange,
                "symbol": series.symbol,
                "timeframe": series.timeframe,
                "timestamp": reading.timestamp,
                "source": series.source,
                "amount": reading.amount,
                "value": reading.value,
            }
        )
    return rows


@dataclass(frozen=True)
class SourceComparison:
    overlap: int
    mismatched: int
    first_mismatch: datetime | None = None

    @property
    def compatible(self) -> bool:
        """Whether verified archive and API readings may be used as one series."""
        return self.overlap >= MIN_OVERLAP and self.mismatched == 0


def compare_sources(
    repo: Repository, exchange_id: str, symbol: str, timeframe: str, api_source: str
) -> SourceComparison:
    """Compare every reading in both the verified archive series and the API.

    Values must match exactly. The original archive series is never used here:
    some of its labels are 5 minutes early.

    Anything that combines the two sources must check `compatible` first.
    """
    api = Series("open_interest", exchange_id, symbol, timeframe, api_source)
    archive = replace(api, source=VERIFIED_SOURCE)
    api_start, api_end, _ = repo.bounds(api)
    if api_start is None or api_end is None:
        return SourceComparison(0, 0)
    api_values = repo.open_interest_values(api, api_start, api_end)
    archive_values = repo.open_interest_values(archive, api_start, api_end)
    shared = sorted(api_values.keys() & archive_values.keys())
    different = [time for time in shared if api_values[time] != archive_values[time]]
    return SourceComparison(len(shared), len(different), different[0] if different else None)
