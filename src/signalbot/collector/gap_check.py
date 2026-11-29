"""Check saved data for gaps without downloading any market data."""

from datetime import datetime, timedelta

from signalbot.collector.funding import unusual_spacing
from signalbot.collector.gaps import missing_ranges
from signalbot.collector.oi_archive import DAY, SOURCE, last_expected_day
from signalbot.config import CollectionConfig
from signalbot.db.repository import Repository, Series
from signalbot.timeutils import TIMEFRAMES, floor_time, last_closed_open


def last_expected(series: Series, config: CollectionConfig, now: datetime) -> datetime:
    step = TIMEFRAMES[series.timeframe]
    if series.dataset == "candles":
        return last_closed_open(
            now, series.timeframe, timedelta(seconds=config.close_delay_seconds)
        )
    if series.source == SOURCE:
        return last_expected_day(now) + DAY - step
    return floor_time(now, step) - step


def check_gaps(
    repo: Repository, config: CollectionConfig, exchange_id: str, now: datetime
) -> int:
    """Update the recorded gaps. Returns how many series were checked."""
    active = repo.active_symbols(exchange_id)
    covered = [item for item in repo.covered_series(exchange_id) if item[0].symbol in active]
    for series, first in covered:
        if series.dataset == "funding":
            times = repo.timestamps(series, first, now)
            repo.reconcile_gaps(series, unusual_spacing(times, first), status="review")
            continue
        last = last_expected(series, config, now)
        step = TIMEFRAMES[series.timeframe]
        present = repo.timestamps(series, first, last) if first <= last else []
        repo.reconcile_gaps(series, missing_ranges(present, first, last, step))
    return len(covered)
