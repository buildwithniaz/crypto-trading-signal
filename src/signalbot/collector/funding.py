"""Collect settled funding rates at their actual settlement times."""

import logging
from collections.abc import Sequence
from datetime import datetime, timedelta

from signalbot.collector.common import Job, SeriesResult, expected_start
from signalbot.db.repository import MissingRange, Series
from signalbot.timeutils import MILLISECOND, floor_time

log = logging.getLogger(__name__)

HOUR = timedelta(hours=1)
LONGEST_INTERVAL = 8 * HOUR
RECHECK = timedelta(hours=24)


async def sync_funding(job: Job, symbol: str) -> SeriesResult:
    series = Series("funding", job.exchange.id, symbol)
    first = expected_start(
        job, series, MILLISECOND, available=job.exchange.capabilities.funding_history
    )
    start = first
    newest = job.repo.bounds(series)[1]
    if not job.full and newest is not None:
        start = max(first, newest - RECHECK)

    rates = await job.exchange.funding(symbol, start, job.now)
    written = job.save(
        series,
        [
            {
                "exchange": series.exchange,
                "symbol": symbol,
                "timestamp": rate.timestamp,
                "rate": rate.rate,
                "source": job.exchange.source,
            }
            for rate in rates
            if rate.timestamp <= job.now  # settled only, never a prediction
        ],
    )
    if not job.full:
        return SeriesResult(written=written)

    unusual = unusual_spacing(job.repo.timestamps(series, first, job.now), first)
    for gap in unusual:
        log.warning("%s: unusual funding spacing %s to %s", symbol, gap.start, gap.end)
    # Intervals can change, so this needs a person to check. It isn't proof of a gap.
    job.repo.reconcile_gaps(series, unusual, status="review")
    return SeriesResult(written=written, missing=sum(gap.missing for gap in unusual))


def unusual_spacing(times: Sequence[datetime], first: datetime) -> list[MissingRange]:
    """Flag spacing over 8 hours, or longer than the spacing both before and after.

    A change of interval (such as 8h to 4h) isn't flagged: it matches one side.
    Settlement times can be a few milliseconds off, so spacing is rounded.
    """
    if not times:
        return []
    found: list[MissingRange] = []
    if times[0] - first > LONGEST_INTERVAL + HOUR:
        count = (times[0] - first) // LONGEST_INTERVAL
        found.append(MissingRange(first, times[0] - MILLISECOND, count))

    rounded = [floor_time(time + HOUR / 2, HOUR) for time in times]
    spacing = [later - earlier for earlier, later in zip(rounded, rounded[1:], strict=False)]
    for index, current in enumerate(spacing):
        neighbours = spacing[max(0, index - 1) : index] + spacing[index + 1 : index + 2]
        normal = min(max(neighbours, default=LONGEST_INTERVAL), LONGEST_INTERVAL)
        # With one neighbour we can't tell a gap from a new interval, so use 8 hours.
        limit = normal if len(neighbours) == 2 else LONGEST_INTERVAL
        if current > limit:
            found.append(
                MissingRange(
                    times[index] + MILLISECOND,
                    times[index + 1] - MILLISECOND,
                    max(1, current // max(normal, HOUR) - 1),
                )
            )
    return found
