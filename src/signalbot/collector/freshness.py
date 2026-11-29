"""Freshness checks. Stale data means no signal."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from signalbot.config import AppConfig, FreshnessConfig
from signalbot.db.repository import Repository, Series
from signalbot.exchange.capabilities import CAPABILITIES
from signalbot.timeutils import TIMEFRAMES, floor_time, last_closed_open


@dataclass(frozen=True)
class Freshness:
    series: Series
    latest: datetime | None
    fresh: bool


def oldest_allowed(series: Series, config: FreshnessConfig, now: datetime) -> datetime:
    """The newest saved row must be at least this recent."""
    if series.dataset == "funding":
        return now - timedelta(hours=config.funding_max_age_hours)
    step = TIMEFRAMES[series.timeframe]
    if series.dataset == "open_interest":
        return floor_time(now, step) - config.open_interest_max_lag_intervals * step
    grace = timedelta(seconds=config.candle_grace_seconds)
    newest_expected = last_closed_open(now, series.timeframe, grace)
    return newest_expected - config.candle_max_lag_intervals * step


def check_symbol(
    repo: Repository, config: AppConfig, exchange_id: str, symbol: str, now: datetime
) -> list[Freshness]:
    """Every series for a symbol. `now` must be exchange time, not this PC's clock."""
    series = [
        Series("candles", exchange_id, symbol, timeframe)
        for timeframe in config.collection.timeframes
    ]
    series.append(Series("funding", exchange_id, symbol))
    series += [
        Series("open_interest", exchange_id, symbol, timeframe, f"{exchange_id}:rest")
        for timeframe in config.collection.open_interest_timeframes
        if timeframe in CAPABILITIES[exchange_id].oi_timeframes
    ]
    results = []
    for item in series:
        latest = repo.bounds(item)[1]
        fresh = latest is not None and latest >= oldest_allowed(item, config.freshness, now)
        results.append(Freshness(item, latest, fresh))
    return results


def watchlist_is_fresh(as_of: datetime, config: FreshnessConfig, now: datetime) -> bool:
    return now - as_of <= timedelta(hours=config.watchlist_max_age_hours)
