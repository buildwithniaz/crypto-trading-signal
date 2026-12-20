"""The startup retry, and safe stops for the bot and the collector."""

import asyncio
from pathlib import Path

import httpx
import pytest
from telegram.error import BadRequest, Forbidden, InvalidToken, NetworkError, TimedOut

from signalbot import stopping
from signalbot.bot.service import connect_with_retry, run_until_stopped, wait_for_stop
from signalbot.db.session import LockLost


def network_error() -> NetworkError:
    error = NetworkError("made up")
    error.__cause__ = httpx.ConnectError("made up")
    return error


class Sleeps:
    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)
        await asyncio.sleep(0)


# --- the startup retry -------------------------------------------------------------


async def test_a_brief_network_drop_at_startup_is_retried() -> None:
    failures = [network_error(), TimedOut(), network_error()]
    calls = 0

    async def connect() -> None:
        nonlocal calls
        calls += 1
        if failures:
            raise failures.pop(0)

    sleeps = Sleeps()
    await connect_with_retry(connect, sleeps)
    assert calls == 4
    assert sleeps.seconds == [5.0, 10.0, 20.0]


@pytest.mark.parametrize("error", [InvalidToken("x"), Forbidden("x"), BadRequest("x")])
async def test_a_refused_token_or_request_is_not_retried(error: Exception) -> None:
    async def connect() -> None:
        raise error

    sleeps = Sleeps()
    with pytest.raises(type(error)):
        await connect_with_retry(connect, sleeps)
    assert sleeps.seconds == []


async def test_it_gives_up_after_about_30_minutes() -> None:
    async def connect() -> None:
        raise network_error()

    sleeps = Sleeps()
    with pytest.raises(NetworkError):
        await connect_with_retry(connect, sleeps)
    assert len(sleeps.seconds) == 34
    assert 28 * 60 <= sum(sleeps.seconds) <= 35 * 60
    assert max(sleeps.seconds) == 60.0


# --- stop requests -------------------------------------------------------------------


def test_requests_are_files_in_the_logs_folder(tmp_path: Path) -> None:
    assert stopping.request_file("bot").parent.name == "logs"
    assert not stopping.requested("bot", tmp_path)
    stopping.request_file("bot", tmp_path).touch()
    assert stopping.requested("bot", tmp_path)
    assert not stopping.requested("collector", tmp_path)
    stopping.clear("bot", tmp_path)
    stopping.clear("bot", tmp_path)  # clearing twice is fine
    assert not stopping.requested("bot", tmp_path)


def test_a_stop_cannot_be_swallowed_by_error_handlers() -> None:
    assert not issubclass(stopping.StopRequested, Exception)


async def test_a_stoppable_sleep_stops_within_2_seconds(tmp_path: Path) -> None:
    clock = [0.0]
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds
        if clock[0] >= 4:
            stopping.request_file("collector", tmp_path).touch()

    wait = stopping.stoppable_sleep("collector", tmp_path, sleep, lambda: clock[0])
    await wait(1.5)  # a short sleep finishes normally
    with pytest.raises(stopping.StopRequested):
        await wait(30)
    assert max(sleeps) <= 2 and clock[0] < 6


async def test_the_collectors_scheduler_stops_at_its_next_sleep(tmp_path: Path) -> None:
    """The real scheduler, with a made-up collector. It stops between updates."""
    from datetime import UTC, datetime, timedelta

    from signalbot.collector.scheduler import Scheduler

    updates: list[str] = []
    now = [datetime(2026, 12, 4, 12, 0, 20, tzinfo=UTC)]

    class Report:
        status = "ok"

    class Collector:
        class config:  # noqa: N801
            class collection:  # noqa: N801
                close_delay_seconds = 10
                timeframes = ["15m"]

            class universe:  # noqa: N801
                from datetime import time

                refresh_time_utc = time(0, 15)

        class exchange:  # noqa: N801
            id = "binanceusdm"

            class retrier:  # noqa: N801
                blocked = None

            @staticmethod
            async def server_time() -> datetime:
                return now[0]

        class repo:  # noqa: N801
            @staticmethod
            def all_members(exchange: str) -> list[str]:
                return ["BTC/USDT:USDT"]

            @staticmethod
            def bounds(series: object) -> tuple[None, datetime, int]:
                return None, datetime(2026, 12, 4, 11, 45, tzinfo=UTC), 1

            @staticmethod
            def latest_snapshot(exchange: str) -> tuple[datetime, list]:
                return datetime(2026, 12, 4, 0, 15, tzinfo=UTC), []

        async def run(self, command: str, **options: object) -> Report:
            updates.append(command)
            # The request arrives while an update is running.
            stopping.request_file("collector", tmp_path).touch()
            await asyncio.sleep(0)
            return Report()

    async def no_wait(seconds: float) -> None:
        # Time moves on as the scheduler sleeps, as it would in real life.
        now[0] += timedelta(seconds=seconds)
        await asyncio.sleep(0)

    collector = Collector()
    scheduler = Scheduler(
        collector,  # type: ignore[arg-type]
        lambda: None,
        sleep=stopping.stoppable_sleep("collector", tmp_path, no_wait),
        local_now=lambda: now[0],
    )
    with pytest.raises(stopping.StopRequested):
        await scheduler.run()
    # The update that was running finished, and it stopped at the next sleep.
    assert updates[0] == "update"
    assert now[0] - datetime(2026, 12, 4, 12, 0, 20, tzinfo=UTC) < timedelta(minutes=3)


# --- the bot -------------------------------------------------------------------------


async def test_the_bot_waits_for_a_message_being_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    flags = {"requested": False}
    busy = [True, True, True, False]
    monkeypatch.setattr("signalbot.bot.service.requested", lambda program: flags["requested"])
    sleeps = Sleeps()

    async def sleep(seconds: float) -> None:
        await sleeps(seconds)
        if len(sleeps.seconds) == 3:
            flags["requested"] = True

    await wait_for_stop(lambda: busy.pop(0), sleep)
    assert sleeps.seconds == [2.0, 2.0, 2.0, 0.5, 0.5, 0.5]


async def test_the_bot_stops_its_work_cleanly_when_asked() -> None:
    cancelled: list[str] = []

    async def work(name: str) -> None:
        try:
            await asyncio.sleep(60)
        finally:
            cancelled.append(name)

    async def stop() -> None:
        await asyncio.sleep(0.01)

    await run_until_stopped([work("updates"), work("scan")], stop())
    assert sorted(cancelled) == ["scan", "updates"]


async def test_losing_the_lock_still_stops_the_bot_with_an_error() -> None:
    async def lose() -> None:
        raise LockLost("made up")

    async def never() -> None:
        await asyncio.sleep(60)

    with pytest.raises(LockLost):
        await run_until_stopped([lose()], never())
