"""Runs the bot: commands, signal updates, scans and the daily summary.

It uses polling, so it needs no open ports and works the same on a VPS. A
problem in one part is logged, and doesn't stop the others. Losing the
database lock stops everything, because another copy could be running.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine
from telegram import Update
from telegram.error import BadRequest, Forbidden, InvalidToken, NetworkError, TelegramError
from telegram.ext import Application

from signalbot.bot.commands import Commands, add_handlers
from signalbot.bot.data import CollectorRun, MarketData
from signalbot.bot.labels import LabelGate
from signalbot.bot.prices import PriceFeed
from signalbot.bot.publisher import Publisher
from signalbot.bot.review import make_reviewer
from signalbot.bot.sender import Sender, TelegramTransport
from signalbot.bot.single import KIND
from signalbot.bot.store import Store
from signalbot.bot.summary import DailySummary, FreshnessSummary
from signalbot.bot.templates import time_text
from signalbot.bot.tracker import SingleFollower, Tracker
from signalbot.bot.worker import Worker
from signalbot.config import AppConfig, TelegramSettings
from signalbot.db.session import LockLost
from signalbot.exchange.client import PublicExchange
from signalbot.scanner.scan import ScanResult
from signalbot.stopping import CHECK_SECONDS, requested
from signalbot.timeutils import TIMEFRAMES, floor_time

log = logging.getLogger(__name__)

SLOT = TIMEFRAMES["15m"]
SCAN_EVERY = timedelta(hours=4)
# Wait this long for every coin's newest candle. After that, scan anyway: coins
# without it are left out.
CANDLE_WAIT = timedelta(minutes=2)
# Too late to start a scan, such as when the bot has only just started.
LATEST_START = timedelta(seconds=150)
SCAN_CHECK_SECONDS = 5
MAX_CLOCK_AGE = timedelta(minutes=5)
# Telegram can be briefly unreachable when the PC starts. About 30 minutes in all.
STARTUP_ATTEMPTS = 35
STARTUP_DELAYS = (5.0, 10.0, 20.0, 40.0)
MAX_STARTUP_DELAY = 60.0
# The longest a stop waits for a message that's being sent.
MAX_STOP_WAIT = 60.0


async def connect_with_retry(
    connect: Callable[[], Awaitable[None]],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    attempts: int = STARTUP_ATTEMPTS,
) -> None:
    """Retry network failures. A refused token or request still fails at once."""
    for attempt in range(1, attempts + 1):
        try:
            await connect()
            return
        except (InvalidToken, Forbidden, BadRequest):
            raise
        except NetworkError as error:
            if attempt == attempts:
                raise
            delay = STARTUP_DELAYS[attempt - 1] if attempt <= len(STARTUP_DELAYS) else MAX_STARTUP_DELAY
            log.warning("can't reach Telegram yet (%s); trying again in %.0fs",
                        type(error).__name__, delay)
            await sleep(delay)


async def wait_for_stop(
    busy: Callable[[], bool],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Returns once a stop is requested and no message is being sent."""
    while not requested("bot"):
        await sleep(CHECK_SECONDS)
    log.info("stop requested; finishing any message being sent")
    waited = 0.0
    while busy() and waited < MAX_STOP_WAIT:
        await sleep(0.5)
        waited += 0.5


class ExchangeClock:
    """This PC's clock, corrected to exchange time."""

    def __init__(
        self,
        server_time: Callable[[], Awaitable[datetime]],
        local_now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._server_time = server_time
        self._local_now = local_now
        self._offset = timedelta()
        self._synced_at: datetime | None = None

    async def sync(self) -> None:
        self._offset = await self._server_time() - self._local_now()
        self._synced_at = self._local_now()

    def now(self) -> datetime:
        return self._local_now() + self._offset

    @property
    def is_synced(self) -> bool:
        if self._synced_at is None:
            return False
        return abs(self._local_now() - self._synced_at) <= MAX_CLOCK_AGE


class ScanSchedule:
    """Scans each 15m close once, after the collector has saved its candles."""

    def __init__(
        self,
        store: Store,
        config: AppConfig,
        clock: ExchangeClock,
        candles_ready: Callable[[datetime], Awaitable[bool]],
        scan: Callable[[], Awaitable[ScanResult]],
        publish: Callable[[ScanResult], Awaitable[int]],
    ) -> None:
        self._store = store
        self._enabled = config.telegram.scanning_enabled
        self._clock = clock
        self._candles_ready = candles_ready
        self._scan = scan
        self._publish = publish
        self._last: datetime | None = None

    def record_missed(self) -> int:
        """On start: log every 4h close since the last record as missed.

        Only after the first recorded scan, so the time before observation isn't
        counted. Returns how many were missed.
        """
        last = self._store.last_scan_slot()
        if not self._enabled or last is None:
            return 0
        now = self._clock.now()
        latest = floor_time(now, SCAN_EVERY)
        if now - latest <= LATEST_START:
            latest -= SCAN_EVERY  # this one can still be scanned
        missed, slot = 0, last + SCAN_EVERY
        while slot <= latest:
            missed += self._store.record_scan(slot, "missed", "the bot wasn't running", now)
            slot += SCAN_EVERY
        return missed

    async def check(self) -> None:
        if not self._enabled or not self._clock.is_synced:
            return
        now = self._clock.now()
        slot = floor_time(now, SLOT)
        # H3, H3-fast and T6 only use 4h closes (T6's Monday rebalance is one too).
        if slot == self._last or slot != floor_time(now, SCAN_EVERY):
            return
        if self._store.paused:
            self._last = slot
            self._store.record_scan(slot, "paused", "the bot was paused", now)
            return
        resumed = self._store.setting("resumed_at")
        if resumed is not None and slot <= datetime.fromisoformat(resumed):
            self._last = slot
            self._store.record_scan(slot, "paused", "missed while paused", now)
            return
        if now - slot > LATEST_START:
            self._last = slot
            log.info("too late to scan %s", slot.isoformat())
            self._store.record_scan(slot, "missed", "the bot started too late", now)
            return
        if now - slot < CANDLE_WAIT and not await self._candles_ready(slot):
            return

        self._last = slot
        started = time.monotonic()
        try:
            result = await self._scan()
            if result.decision_time != slot:
                raise ValueError(f"the scan used {result.decision_time.isoformat()}")
            sent = await self._publish(result)
            outcome = (
                f"{len(result.candidates)} found, {sent} queued, "
                f"{len(result.skipped)} not scanned"
            )
            status = "done"
        except Exception as error:
            log.error("scan failed: %s", type(error).__name__)
            outcome = f"⚠️ failed ({type(error).__name__})"
            status = "failed"
        seconds = time.monotonic() - started
        text = f"{time_text(slot)}: {outcome}, {seconds:.0f}s"
        self._store.save_setting("last_scan", text, self._clock.now())
        self._store.record_scan(slot, status, f"{outcome}, {seconds:.0f}s", self._clock.now())


async def repeat(
    name: str, work: Callable[[], Awaitable[None]], seconds: float
) -> None:
    """Keep going after any error, except losing the lock."""
    while True:
        try:
            await work()
        except LockLost:
            raise
        except Exception as error:
            # The type only: some errors include the token or a full URL.
            log.error("%s failed: %s", name, type(error).__name__)
        await asyncio.sleep(seconds)


async def run_until_stopped(
    work: list[Awaitable[None]], stop: Awaitable[None]
) -> None:
    """Run until a stop is requested. An error such as losing the lock is raised."""
    tasks = [asyncio.ensure_future(item) for item in work]
    stopper = asyncio.ensure_future(stop)
    try:
        done, _ = await asyncio.wait([*tasks, stopper], return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in [*tasks, stopper]:
            task.cancel()
        await asyncio.gather(*tasks, stopper, return_exceptions=True)
    for task in done:
        if task is not stopper:
            task.result()  # raises its error


async def run_bot(
    config: AppConfig,
    settings: TelegramSettings,
    engine: Engine,
    check_lock: Callable[[], None],
) -> None:
    """Runs until it's stopped or loses the lock. Only call this with the lock held."""
    exchange_id = config.exchange.primary
    telegram = config.telegram
    async with PublicExchange(exchange_id, config.retry) as exchange:
        clock = ExchangeClock(exchange.server_time)
        store = Store(engine)
        gate = LabelGate(config)
        data = MarketData(engine, config, exchange_id)
        worker = Worker(telegram.scan_timeout_seconds)
        application: Application[Any, Any, Any, Any, Any, Any] = (
            Application.builder()
            .token(settings.bot_token.get_secret_value())
            .job_queue(None)
            .build()
        )
        transport = TelegramTransport(application.bot, settings.chat_id)
        sender = Sender(store, transport, gate, now=clock.now)
        prices = PriceFeed(exchange, telegram, data.closed_15m)
        follower = SingleFollower(store, gate, prices, exchange, clock.now)
        # Add a follower here for each new kind of signal.
        tracker = Tracker(store, gate, {KIND: follower}, clock.now)
        publisher = Publisher(
            store, sender, gate, tracker, make_reviewer(telegram, clock.now), config, clock.now
        )

        async def freshness() -> FreshnessSummary:
            return await asyncio.to_thread(data.freshness, clock.now())

        async def last_run() -> CollectorRun | None:
            return await asyncio.to_thread(data.last_run)

        async def candles_ready(close: datetime) -> bool:
            return await asyncio.to_thread(data.has_candles_until, close)

        async def follow() -> None:
            check_lock()
            store.touch_uptime(run, clock.now())
            await sender.flush()
            # Without the exchange's time, nothing can be checked.
            await clock.sync()
            await tracker.tick()
            await sender.flush()

        summary = DailySummary(
            store, sender, telegram, worker.summary, freshness, clock.now
        )
        schedule = ScanSchedule(
            store, config, clock, candles_ready, worker.scan, publisher.publish
        )
        commands = Commands(store, sender, telegram, freshness, last_run, clock.now)
        add_handlers(application, commands, settings)

        if cut_off := store.recover_interrupted(clock.now()):
            log.warning("%d message(s) may not have arrived, and won't be resent", cut_off)
        try:
            await clock.sync()
        except Exception as error:
            log.warning("no exchange time yet: %s", type(error).__name__)
        if clock.is_synced and (missed := schedule.record_missed()):
            log.warning("%d 4h close(s) were missed while the bot was off", missed)
        run = store.start_uptime(clock.now())

        def polling_failed(error: TelegramError) -> None:
            log.warning("Telegram polling failed: %s", type(error).__name__)

        await connect_with_retry(application.initialize)
        try:
            await application.start()
            assert application.updater is not None
            try:
                # Commands sent while the bot was off are kept and still work.
                await application.updater.start_polling(
                    allowed_updates=[Update.MESSAGE],
                    drop_pending_updates=False,
                    error_callback=polling_failed,
                    bootstrap_retries=5,
                )
                log.info("the bot is running; use the Stop script or Ctrl+C to stop it")
                await run_until_stopped(
                    [
                        repeat("updates", follow, telegram.poll_seconds),
                        repeat("summary", summary.check, telegram.poll_seconds),
                        repeat("scan", schedule.check, SCAN_CHECK_SECONDS),
                    ],
                    wait_for_stop(sender.busy),
                )
                log.info("the bot stopped cleanly")
            finally:
                if application.updater.running:
                    await application.updater.stop()
                if application.running:
                    await application.stop()
        finally:
            await application.shutdown()
