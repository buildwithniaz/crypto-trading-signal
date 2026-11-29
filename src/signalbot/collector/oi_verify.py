"""Find each archive day's time shift, and save a corrected copy of clear days.

Binance's archive labels have changed between matching the API and being 5
minutes early, which would leak future data. Each reading's value / amount is
the mark price when it was taken, so 5m mark prices show its real time.

That price can't show whether the amount is right, so oi_quality.py adds checks
for wrong values and for jumps that affect many coins at once.

The 5m prices stay in memory and are never written to the database or disk.
The original archive readings are never changed.
"""

import logging
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from statistics import median

from signalbot.collector.oi_archive import (
    DAY,
    SOURCE,
    OpenInterestArchive,
    last_expected_day,
    parse_metrics,
)
from signalbot.collector.oi_quality import (
    reversing_jumps,
    shared_jump_days,
    value_matches_price,
)
from signalbot.concurrency import run_limited
from signalbot.config import AppConfig
from signalbot.db.repository import Repository, Row, Series
from signalbot.exchange.client import (
    InvalidData,
    Market,
    MarkPrice,
    OpenInterestData,
    PublicExchange,
)
from signalbot.timeutils import TIMEFRAMES, floor_time

log = logging.getLogger(__name__)

VERIFIED_SOURCE = "binance-vision:metrics-verified"
M5 = TIMEFRAMES["5m"]
# Steps of 5 minutes. Only 0 and +1 are accepted; the rest are there to rule them out.
CANDIDATES = (-2, -1, 0, 1, 2)
RESULTS = {0: "0", 1: "5m"}

# Set before the full run, using days outside the API overlap (Nov 2026).
MIN_READINGS = 200  # of 288 in a day
MIN_BLOCK_READINGS = 24  # of 48 in 4 hours
MIN_HOUR_READINGS = 6  # of 12 in an hour
DAY_SEPARATION = 10.0
BLOCK_SEPARATION = 5.0
HOUR_CONTRADICTION = 3.0
MAX_ERROR_BP = 5.0
BLOCK_HOURS = 4


@dataclass(frozen=True)
class DayCheck:
    day: date
    result: str  # "0", "5m" or "unclear"
    reason: str
    readings: int = 0
    error_bp: float | None = None
    separation: float | None = None

    @property
    def shift(self) -> timedelta | None:
        return {"0": timedelta(), "5m": M5}.get(self.result)


def _errors(
    prices: Mapping[datetime, Decimal],
    marks: Mapping[datetime, MarkPrice],
    labels: Sequence[datetime],
) -> dict[int, float]:
    """Median price error in bp for each shift, using the same readings for all."""
    return {
        shift: median(
            float(abs(prices[label] - marks[label + shift * M5].open) / prices[label]) * 10_000
            for label in labels
        )
        for shift in CANDIDATES
    }


def _separation(errors: Mapping[int, float], chosen: int) -> float:
    """How many times better the chosen shift fits than the next best."""
    other = min(error for shift, error in errors.items() if shift != chosen)
    if other == 0:
        return 0.0  # prices didn't move, so this proves nothing
    return min(other / max(errors[chosen], 1e-6), 1e6)


def usable_prices(
    readings: Sequence[OpenInterestData], marks: Mapping[datetime, MarkPrice]
) -> dict[datetime, Decimal]:
    """Each reading's price, if there are mark prices to check it with."""
    return {
        reading.timestamp: reading.value / reading.amount
        for reading in readings
        if reading.amount
        and reading.value
        and all(reading.timestamp + shift * M5 in marks for shift in CANDIDATES)
    }


def classify_day(
    day: datetime, readings: Sequence[OpenInterestData], marks: Mapping[datetime, MarkPrice]
) -> DayCheck:
    """Any doubt gives "unclear"."""
    prices = usable_prices(readings, marks)
    labels = sorted(prices)
    if len(labels) < MIN_READINGS:
        return DayCheck(day.date(), "unclear", "too few readings", len(labels))

    errors = _errors(prices, marks, labels)
    chosen = min(CANDIDATES, key=lambda shift: errors[shift])
    separation = _separation(errors, chosen)

    def unclear(reason: str) -> DayCheck:
        return DayCheck(
            day.date(), "unclear", reason, len(labels), errors[chosen], separation
        )

    if separation < DAY_SEPARATION:
        return unclear("no shift fits clearly better")
    if chosen not in RESULTS:
        return unclear(f"unexpected shift of {5 * chosen:+d} minutes")
    if errors[chosen] > MAX_ERROR_BP:
        return unclear("price error too large")

    # Every part of the day must support the same shift.
    for start in range(0, 24, BLOCK_HOURS):
        part = [label for label in labels if start <= label.hour < start + BLOCK_HOURS]
        if len(part) < MIN_BLOCK_READINGS:
            return unclear(f"too few readings from {start:02d}:00")
        if _separation(_errors(prices, marks, part), chosen) < BLOCK_SEPARATION:
            return unclear(f"not clear for the 4 hours from {start:02d}:00")
    for hour in range(24):
        part = [label for label in labels if label.hour == hour]
        if len(part) < MIN_HOUR_READINGS:
            continue
        hour_errors = _errors(prices, marks, part)
        best = min(hour_errors.values())
        if hour_errors[chosen] > max(best * HOUR_CONTRADICTION, 0.01):
            return unclear(f"different shift in the hour from {hour:02d}:00")

    # Medians can hide single bad values, so check every reading. One failure
    # puts the rest of the day's data in doubt.
    for label in labels:
        if not value_matches_price(prices[label], label + chosen * M5, marks):
            return unclear(f"value doesn't match the price at {label:%H:%M}")

    return DayCheck(
        day.date(), RESULTS[chosen], "clear", len(labels), errors[chosen], separation
    )


@dataclass
class VerifyReport:
    run_id: uuid.UUID
    status: str = "running"
    coins: int = 0
    days: Counter[str] = field(default_factory=Counter)
    readings: int = 0
    conflicts: int = 0
    # Days newly excluded by the cross-coin check.
    excluded: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


class ArchiveVerifier:
    def __init__(
        self,
        exchange: PublicExchange,
        archive: OpenInterestArchive,
        repo: Repository,
        config: AppConfig,
    ) -> None:
        if not exchange.capabilities.has_oi_archive:
            raise ValueError(f"{exchange.id} has no open interest archive")
        self.exchange = exchange
        self.archive = archive
        self.repo = repo
        self.config = config
        self.timeframes = config.collection.open_interest_timeframes
        self._excluded: dict[date, str] = {}

    async def run(
        self, *, symbols: Sequence[str] | None = None, recheck: bool = False
    ) -> VerifyReport:
        report = VerifyReport(self.repo.start_run("oi verify", self.exchange.id))
        try:
            now = await self.exchange.server_time()
            markets = {market.symbol: market for market in await self.exchange.markets()}
            wanted = list(symbols or self.repo.all_members(self.exchange.id))
            report.coins = len(wanted)
            # Do this first, so it still happens if a coin fails later.
            self._excluded = self.repo.excluded_days(self.exchange.id) | {
                item.day: item.reason for item in self.config.open_interest.excluded_days
            }
            self._exclude(self._excluded)
            # One coin at a time, so only one coin's data is in memory.
            for number, symbol in enumerate(wanted, start=1):
                label = f"{symbol} ({number}/{len(wanted)})"
                try:
                    if symbol not in markets:
                        raise InvalidData("no longer listed")
                    await self._verify(markets[symbol], now, recheck, report, label)
                except Exception as error:  # noqa: BLE001 - one coin can't stop the others
                    # Nothing from this coin's run was saved.
                    log.error("%s failed: %s: %s", label, type(error).__name__, error)
                    report.errors[symbol] = f"{type(error).__name__}: {error}"
            self._check_across_coins(report)
            if not report.errors:
                report.status = "ok"
            else:
                report.status = "failed" if len(report.errors) == len(wanted) else "partial"
        except BaseException as error:
            report.status = "failed"
            report.errors["run"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            self.repo.finish_run(
                report.run_id,
                report.status,
                {
                    "coins": report.coins,
                    "days": dict(report.days),
                    "inserted": report.readings,
                    "conflicts": report.conflicts,
                    "excluded": report.excluded,
                    "errors": report.errors,
                },
            )
        return report

    def _exclude(self, days: Mapping[date, str]) -> None:
        removed = self.repo.exclude_days(self.exchange.id, VERIFIED_SOURCE, days)
        if removed:
            log.warning("removed %d verified readings on excluded days", removed)

    def _check_across_coins(self, report: VerifyReport) -> None:
        """Always uses every coin's saved readings, even if only some were checked."""
        jumps = {
            symbol: reversing_jumps(
                self.repo.open_interest_amounts(
                    Series("open_interest", self.exchange.id, symbol, "30m", VERIFIED_SOURCE)
                )
            )
            for symbol in self.repo.checked_symbols(self.exchange.id)
        }
        found = shared_jump_days(jumps)
        for day, reason in found.items():
            if day not in self._excluded:
                log.warning("excluding %s for every coin: %s", day, reason)
                report.excluded[day.isoformat()] = reason
        self._excluded = found | self._excluded
        self._exclude(self._excluded)

    async def _verify(
        self, market: Market, now: datetime, recheck: bool, report: VerifyReport, label: str
    ) -> None:
        starts = {
            timeframe: self.repo.coverage_start(
                Series("open_interest", self.exchange.id, market.symbol, timeframe, SOURCE)
            )
            for timeframe in self.timeframes
        }
        known = [start for start in starts.values() if start is not None]
        if len(known) != len(starts):
            raise InvalidData("archive not collected yet: run a backfill first")

        first, last = floor_time(min(known), DAY), last_expected_day(now)
        expected = {first + i * DAY for i in range((last - first) // DAY + 1)}
        done: set[datetime] = set()
        if not recheck:
            results = self.repo.shift_results(self.exchange.id, market.symbol)
            done = {day for day in expected if day.date() in results}
        new = expected - done
        # Redo the day before each new one: its 23:55 reading may belong to 00:00.
        days = sorted(new | {day - DAY for day in new if day - DAY in expected})

        checks: list[DayCheck] = []
        claims: dict[datetime, set[tuple[Decimal, Decimal]]] = {}
        for day, outcome in await run_limited(
            days, self.config.collection.archive_concurrency, lambda d: self._check(market, d)
        ):
            if isinstance(outcome, Exception):
                raise RuntimeError(f"{day.date()}: {outcome}") from outcome
            check, readings = outcome
            checks.append(check)
            for time, reading in readings:
                claims.setdefault(time, set()).add((reading.amount, reading.value))

        # Two days can claim the same time (23:55 + 5 min = 00:00). If they
        # disagree, neither is used.
        conflicts = sorted(time for time, values in claims.items() if len(values) > 1)
        rows: list[Row] = [
            {
                "exchange": self.exchange.id,
                "symbol": market.symbol,
                "timeframe": timeframe,
                "timestamp": time,
                "source": VERIFIED_SOURCE,
                "amount": amount,
                "value": value,
            }
            for time, values in claims.items()
            if len(values) == 1
            for amount, value in values
            for timeframe, start in starts.items()
            if time >= start and floor_time(time, TIMEFRAMES[timeframe]) == time
        ]
        saved = self.repo.save_verified_open_interest(
            self.exchange.id,
            market.symbol,
            VERIFIED_SOURCE,
            [vars(check) for check in checks],
            rows,
            conflicts,
            replace=recheck,
        )
        counts = Counter(check.result for check in checks if recheck or _utc(check) in new)
        report.days += counts
        report.readings += saved
        report.conflicts += len(conflicts)
        log.info(
            "%s: %s, %d readings saved, %d conflicts", label, dict(counts), saved, len(conflicts)
        )

    async def _check(
        self, market: Market, day: datetime
    ) -> tuple[DayCheck, list[tuple[datetime, OpenInterestData]]]:
        if day.date() in self._excluded:
            reason = f"excluded: {self._excluded[day.date()]}"
            return DayCheck(day.date(), "unclear", reason), []
        content = await self.archive.download(market.market_id, day)
        if content is None:
            return DayCheck(day.date(), "unclear", "no archive file"), []
        try:
            readings = parse_metrics(content, market.market_id, day, M5)
        except InvalidData as error:
            log.warning("%s %s: %s", market.symbol, day.date(), error)
            return DayCheck(day.date(), "unclear", "unreadable archive file"), []

        marks = await self.exchange.mark_prices_5m(
            market.symbol, day + min(CANDIDATES) * M5, day + DAY - M5 + max(CANDIDATES) * M5
        )
        check = classify_day(day, readings, marks)
        if check.shift is None:
            return check, []
        # Only corrected times on the half hour are kept. Nothing is interpolated.
        # So are only readings whose value could be checked.
        checked = usable_prices(readings, marks)
        corrected = [
            (reading.timestamp + check.shift, reading)
            for reading in readings
            if reading.timestamp in checked
        ]
        half_hour = TIMEFRAMES["30m"]
        return check, [item for item in corrected if floor_time(item[0], half_hour) == item[0]]


def _utc(check: DayCheck) -> datetime:
    return datetime(check.day.year, check.day.month, check.day.day, tzinfo=UTC)
