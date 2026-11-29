"""Collect closed candles. Backfill, updates and repair all use this code."""

import logging
from dataclasses import replace
from datetime import datetime, timedelta

from signalbot.collector.common import (
    Job,
    SeriesResult,
    expected_start,
    ranges_to_fetch,
    record_gaps,
)
from signalbot.collector.gaps import missing_ranges, pages
from signalbot.db.repository import Row, Series, WriteResult
from signalbot.exchange.client import CandleData, InvalidData
from signalbot.timeutils import TIMEFRAMES, last_closed_open

log = logging.getLogger(__name__)


async def sync_candles(job: Job, symbol: str, timeframe: str) -> SeriesResult:
    series = Series("candles", job.exchange.id, symbol, timeframe)
    step = TIMEFRAMES[timeframe]
    first = expected_start(job, series, step)
    last = last_closed_open(job.now, timeframe, timedelta(seconds=job.config.close_delay_seconds))
    if first > last:
        return SeriesResult()

    newest = job.repo.bounds(series)[1]
    # Also fetch the newest saved candles again, in case the exchange revised them.
    recheck_from = None
    if newest is not None:
        recheck_from = max(first, newest - (job.config.refetch_candles - 1) * step)

    written = WriteResult()
    if not job.full and recheck_from is not None:
        for start, end in pages(recheck_from, last, step, job.exchange.capabilities.candle_page):
            written += await _fetch(job, series, start, end, last)
        return SeriesResult(written=written)

    missing = missing_ranges(job.repo.timestamps(series, first, last), first, last, step)
    for gap in ranges_to_fetch(job, series, missing):
        for start, end in pages(
            gap.start, gap.end, step, job.exchange.capabilities.candle_page
        ):
            # Each page is saved at once, so an interrupted run keeps its progress.
            written += await _fetch(job, series, start, end, last)
    if recheck_from is not None:
        written += await _fetch(job, series, recheck_from, min(newest, last), last)

    missing = missing_ranges(job.repo.timestamps(series, first, last), first, last, step)
    return replace(record_gaps(job, series, missing), written=written)


async def _fetch(
    job: Job, series: Series, start: datetime, end: datetime, last_closed: datetime
) -> WriteResult:
    candles = await job.exchange.candles(series.symbol, series.timeframe, start, end)
    written = job.save(
        series, [_row(job, series, candle, start, last_closed) for candle in candles]
    )
    log.debug(
        "run=%s %s %s %s %s..%s: %d candles, %s",
        job.run_id, series.exchange, series.symbol, series.timeframe, start, end,
        len(candles), written,
    )
    return written


def _row(
    job: Job, series: Series, candle: CandleData, grid: datetime, last_closed: datetime
) -> Row:
    step = TIMEFRAMES[series.timeframe]
    if (candle.timestamp - grid) % step:
        raise InvalidData(f"{series} candle at an unexpected time: {candle.timestamp}")
    if candle.timestamp > last_closed:
        # Final safeguard against look-ahead: an unclosed candle is never saved.
        raise InvalidData(f"{series} candle is not closed yet: {candle.timestamp}")
    return {
        "exchange": series.exchange,
        "symbol": series.symbol,
        "timeframe": series.timeframe,
        "timestamp": candle.timestamp,
        "close_time": candle.timestamp + step,
        "open": candle.open,
        "high": candle.high,
        "low": candle.low,
        "close": candle.close,
        "volume": candle.volume,
        "source": job.exchange.source,
    }
