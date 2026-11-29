"""Keep data current: update after each 15m close, and run daily checks."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time, timedelta

from signalbot.collector.runner import Collector
from signalbot.db.repository import Series
from signalbot.exchange.retry import AccessBlocked
from signalbot.timeutils import TIMEFRAMES, floor_time
from signalbot.universe.selector import refresh_universe

log = logging.getLogger(__name__)

SLOT = TIMEFRAMES["15m"]
# Funding and open interest are published later than candles.
SLOW_DATA_DELAY = timedelta(minutes=2)
# Coins further behind than this are left to maintenance, which runs in the
# background, so a long backfill can't delay everyone else's new candles.
MAX_UPDATE_LAG = timedelta(days=2)
MAINTENANCE_RETRY = timedelta(hours=1)
ERROR_PAUSE = timedelta(minutes=1)
# Sleep in short steps, so we notice quickly when the PC wakes from sleep.
MAX_SLEEP = timedelta(seconds=30)


def most_recent(daily: time, now: datetime) -> datetime:
    """The latest time that this daily UTC time occurred."""
    today = datetime.combine(now.date(), daily, tzinfo=UTC)
    return today if today <= now else today - timedelta(days=1)


class Scheduler:
    def __init__(
        self,
        collector: Collector,
        check_lock: Callable[[], None],
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        local_now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.collector = collector
        self._check_lock = check_lock
        self._sleep = sleep
        self._local_now = local_now
        self._offset = timedelta()  # exchange time minus this PC's time
        self._maintenance: asyncio.Task[None] | None = None
        self._maintenance_due = datetime.min.replace(tzinfo=UTC)
        self._candle_delay = timedelta(
            seconds=collector.config.collection.close_delay_seconds + 1
        )

    async def run(self) -> None:
        """Run until stopped, the exchange blocks access, or the lock is lost."""
        try:
            while True:
                # Never continue without the lock, or if access was refused.
                self._check_lock()
                if self.collector.exchange.retrier.blocked:
                    raise AccessBlocked(self.collector.exchange.retrier.blocked)
                try:
                    await self._cycle()
                except AccessBlocked:
                    raise
                except Exception:
                    log.exception("update failed; trying again in %s", ERROR_PAUSE)
                    await self._sleep_until(self._now() + ERROR_PAUSE)
        finally:
            if self._maintenance is not None:
                self._maintenance.cancel()
                await asyncio.gather(self._maintenance, return_exceptions=True)

    async def _cycle(self) -> None:
        now = await self._sync_clock()
        slot = floor_time(now - self._candle_delay, SLOT)

        candles_ok = await self._update(["candles"])
        self._start_maintenance_if_due()

        await self._sleep_until(slot + SLOW_DATA_DELAY)
        datasets = ["funding", "open_interest"]
        if not candles_ok:
            datasets.insert(0, "candles")
        await self._update(datasets)
        await self._sleep_until(slot + SLOT + self._candle_delay)

    async def _update(self, datasets: list[str]) -> bool:
        behind = self._far_behind()
        if behind:
            log.info("left to maintenance: %s", ", ".join(sorted(behind)))
        if not self.collector.repo.all_members(self.collector.exchange.id):
            log.info("no watchlist yet; maintenance will create one")
            return True
        report = await self.collector.run("update", full=False, datasets=datasets, skip=behind)
        return report.status == "ok"

    def _far_behind(self) -> set[str]:
        collector = self.collector
        oldest = self._now() - MAX_UPDATE_LAG
        behind = set()
        for symbol in collector.repo.all_members(collector.exchange.id):
            for timeframe in collector.config.collection.timeframes:
                series = Series("candles", collector.exchange.id, symbol, timeframe)
                newest = collector.repo.bounds(series)[1]
                if newest is None or newest < oldest:
                    behind.add(symbol)
                    break
        return behind

    def _start_maintenance_if_due(self) -> None:
        if self._maintenance is not None and not self._maintenance.done():
            return
        if self._now() >= self._maintenance_due:
            self._maintenance = asyncio.create_task(self._maintain())

    async def _maintain(self) -> None:
        """Refresh the watchlist if due, then check and repair the whole history."""
        collector = self.collector
        started = self._now()
        daily = collector.config.universe.refresh_time_utc
        ok = False
        try:
            snapshot = collector.repo.latest_snapshot(collector.exchange.id)
            refreshed = True
            if snapshot is None or snapshot[0] < most_recent(daily, started):
                refreshed = await self._refresh_universe()
            report = await collector.run("maintenance", full=True)
            ok = refreshed and report.status == "ok"
        except Exception:
            log.exception("maintenance failed")
        if ok:
            self._maintenance_due = most_recent(daily, started) + timedelta(days=1)
        else:
            self._maintenance_due = self._now() + MAINTENANCE_RETRY
        log.info("next maintenance: %s", self._maintenance_due.isoformat())

    async def _refresh_universe(self) -> bool:
        collector = self.collector
        try:
            await refresh_universe(
                collector.exchange,
                collector.repo,
                collector.config.universe,
                collector.config.collection.symbol_concurrency,
            )
        except Exception:
            log.exception("watchlist refresh failed; keeping the previous one")
            return False
        return True

    async def _sync_clock(self) -> datetime:
        self._offset = await self.collector.exchange.server_time() - self._local_now()
        return self._now()

    def _now(self) -> datetime:
        return self._local_now() + self._offset

    async def _sleep_until(self, target: datetime) -> None:
        while (remaining := target - self._now()) > timedelta():
            await self._sleep(min(remaining, MAX_SLEEP).total_seconds())
