"""Commands, the daily summary, scan times and the scan process."""

import asyncio
import sys
import time
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from bot_helpers import (
    MINUTE,
    OWNER,
    T0,
    TOKEN,
    Clock,
    FakeTelegram,
    make_gate,
    make_signal,
    make_store,
)
from telegram import Chat, Message, MessageEntity, Update, User
from telegram.error import TimedOut
from telegram.ext import Application
from test_bot_publisher import candidate, disabled, enabled

from signalbot.bot.commands import Commands, add_handlers
from signalbot.bot.data import CollectorRun, collector_is_running
from signalbot.bot.labels import has_label
from signalbot.bot.model import Message as Outgoing
from signalbot.bot.model import MessageStatus, Status
from signalbot.bot.sender import Sender, TelegramTransport
from signalbot.bot.service import ExchangeClock, ScanSchedule, repeat
from signalbot.bot.single import sent_state
from signalbot.bot.summary import DailySummary, FreshnessSummary, summary_text
from signalbot.bot.worker import SCAN, VIEW, WorkerFailed, run_process
from signalbot.config import TelegramSettings, load_config
from signalbot.db.session import LockLost
from signalbot.scanner.market_view import FundingExtreme, MarketView
from signalbot.scanner.scan import ScanResult

CONFIG = load_config()
SETTINGS = TelegramSettings(
    _env_file=None, bot_token=TOKEN, chat_id=OWNER, admin_user_id=OWNER
)
FRESH = FreshnessSummary(T0, True, {"candles 15m": (21, 21), "funding": (21, 21)})
STALE = FreshnessSummary(T0, False, {"candles 15m": (20, 21)})
VIEW_1 = MarketView(
    time=T0,
    source="binanceusdm:rest",
    watchlist_as_of=T0 - timedelta(hours=13),
    watchlist_fresh=True,
    watchlist=["BTC/USDT:USDT", "SOL/USDT:USDT"],
    btc_regime="RANGE",
    btc_until=T0 - timedelta(hours=2),
    highest=[FundingExtreme("SOL/USDT:USDT", 0.0005, 0.97, T0 - timedelta(hours=6))],
    no_funding=["BTC/USDT:USDT"],
)


class Bot:
    def __init__(self, *responses: Any, freshness: FreshnessSummary = FRESH) -> None:
        self.store, self.clock = make_store(), Clock()
        self.telegram = FakeTelegram(*responses)
        transport = TelegramTransport(self.telegram.bot(), OWNER)
        self.sender = Sender(
            self.store, transport, make_gate(), now=self.clock.now, sleep=self.clock.sleep
        )
        self.run: CollectorRun | None = CollectorRun(T0 - MINUTE, "ok")
        self.views = 0

        async def get_freshness() -> FreshnessSummary:
            return freshness

        async def last_run() -> CollectorRun | None:
            return self.run

        async def view() -> MarketView:
            self.views += 1
            return VIEW_1

        self.commands = Commands(
            self.store, self.sender, CONFIG.telegram, get_freshness, last_run, self.clock.now
        )
        self.summary = DailySummary(
            self.store, self.sender, CONFIG.telegram, view, get_freshness, self.clock.now
        )

    async def command(self, name: str, update_id: int = 1) -> str:
        await self.commands.handle(name, update_id)
        return self.texts[-1]

    @property
    def texts(self) -> list[str]:
        return [item["text"] for item in self.telegram.sent]


# --- commands ------------------------------------------------------------------


async def test_help_lists_every_command() -> None:
    bot = Bot()
    text = await bot.command("help")
    for name in ("help", "status", "open", "stats", "pause", "resume"):
        assert f"/{name}" in text
    assert "for observation only" in text
    assert "no buying or selling" in text
    assert set(bot.commands.replies) == {
        "help", "status", "open", "stats", "pause", "resume",
    }


async def test_a_repeated_command_is_only_answered_once() -> None:
    bot = Bot()
    await bot.command("help", 5)
    await bot.command("help", 5)
    assert len(bot.texts) == 1
    await bot.command("help", 6)
    assert len(bot.texts) == 2


async def test_status_shows_problems() -> None:
    text = await Bot().command("status")
    assert "Bot: ▶️ running" in text
    assert "Scanning: on" in text
    assert "Collector: running" in text
    assert "Unconfirmed" not in text

    bot = Bot(TimedOut(), freshness=STALE)
    bot.run = CollectorRun(T0 - timedelta(hours=1), "ok")
    await bot.commands.handle("help", 1)  # its reply is unconfirmed
    text = await bot.command("status", 2)
    assert "NOT RUNNING" in text
    assert "candles 15m: 20/21 fresh ⚠️ STALE" in text
    assert "Stale data means no signal." in text
    assert "Unconfirmed: 1" in text


def test_the_collector_must_have_run_recently() -> None:
    assert not collector_is_running(None, T0)
    assert collector_is_running(CollectorRun(T0 - 20 * MINUTE, "ok"), T0)
    assert not collector_is_running(CollectorRun(T0 - 21 * MINUTE, "ok"), T0)


async def test_open_and_stats_are_labelled() -> None:
    bot = Bot()
    from test_bot_tracker import make_plan

    signal = make_signal(plan=make_plan().model_dump(mode="json"))
    bot.store.add_signal(signal, Status.QUEUED, T0)
    bot.store.change_signal(
        signal.id, Status.QUEUED, Status.WAITING,
        sent_state(T0).model_dump(mode="json"), T0,
    )
    text = await bot.command("open", 1)
    assert has_label(text)
    assert signal.id in text
    assert "(waiting)" in text
    assert "Waiting and open signals: 1" in text
    assert has_label(await bot.command("stats", 2))


async def test_pause_stops_queued_signals_but_not_updates() -> None:
    bot = Bot()
    signal = make_signal()
    bot.store.add_signal(signal, Status.OPEN, T0)
    for kind in ("signal", "summary", "update"):
        bot.store.queue(Outgoing(kind, kind, "x", signal.id), T0)
    text = await bot.command("pause")
    assert "Paused" in text
    assert bot.store.paused
    assert bot.store.message("signal").status == MessageStatus.EXPIRED  # type: ignore[union-attr]
    assert bot.store.message("summary").status == MessageStatus.EXPIRED  # type: ignore[union-attr]
    assert bot.store.queued() == ["update"]
    assert "paused" in await bot.command("status", 2)


async def test_resume_remembers_when_it_happened() -> None:
    bot = Bot()
    assert "isn't paused" in await bot.command("resume", 1)
    assert bot.store.setting("resumed_at") is None
    await bot.command("pause", 2)
    bot.clock.time += MINUTE
    assert "Resumed" in await bot.command("resume", 3)
    assert not bot.store.paused
    assert bot.store.setting("resumed_at") == (T0 + MINUTE).isoformat()


def update(text: str, user: int = OWNER, chat: int = OWNER, kind: str = Chat.PRIVATE) -> Update:
    command = MessageEntity(MessageEntity.BOT_COMMAND, 0, len(text))
    message = Message(
        1, datetime(2026, 12, 10, tzinfo=UTC), Chat(chat, kind),
        from_user=User(user, "Test", False), text=text, entities=[command],
    )
    return Update(9, message=message)


async def test_only_the_owners_commands_reach_the_bot() -> None:
    bot = Bot()
    application = (
        Application.builder().bot(bot.telegram.bot()).updater(None).job_queue(None).build()
    )
    add_handlers(application, bot.commands, SETTINGS)
    handlers = [item for group in application.handlers.values() for item in group]

    def accepted(item: Update) -> bool:
        for message in (item.message,):
            assert message is not None
            message.set_bot(FakeBotName())  # type: ignore[arg-type]
        return any(
            check is not None and check is not False
            for check in (handler.check_update(item) for handler in handlers)
            if not (isinstance(check, tuple) and not check[1])
        )

    for name in (*bot.commands.replies, "start"):
        assert accepted(update(f"/{name}")), name
        assert not accepted(update(f"/{name}", user=5)), name
        assert not accepted(update(f"/{name}", user=5, chat=5)), name
        assert not accepted(update(f"/{name}", chat=-100, kind=Chat.SUPERGROUP)), name
    assert not accepted(update("/buy"))
    assert bot.texts == []


class FakeBotName:
    username = "made_up_bot"


# --- the daily summary ----------------------------------------------------------


def test_the_summary_has_everything_the_user_asked_for() -> None:
    text = summary_text(VIEW_1, FRESH, late=False)
    for part in (
        "BTC regime: RANGE (4h candles to 2026-12-10 12:00 UTC)",
        "Watchlist (2), 2026-12-10 01:00 UTC:\nBTC, SOL",
        "SOL +0.0500% (higher than 97%, settled 10 Dec 08:00)",
        "Bottom 10%: none",
        "Unavailable (missing, overdue or too little history): BTC",
        "candles 15m: 21/21 fresh",
        "Source: binanceusdm:rest",
        "Information only. Not financial advice.",
    ):
        assert part in text
    assert "STALE" not in text


def test_missing_or_stale_data_is_never_hidden() -> None:
    empty = MarketView(T0, "binanceusdm:rest")
    text = summary_text(empty, FreshnessSummary(T0, False, {}), late=True)
    assert text.startswith("LATE:")
    assert "BTC regime: unavailable" in text
    assert "Watchlist: unavailable" in text
    assert "no data" in text
    assert "candles 15m: 20/21 fresh ⚠️ STALE" in summary_text(VIEW_1, STALE, late=False)


async def test_the_summary_is_sent_once_at_its_fixed_time() -> None:
    bot = Bot()
    bot.clock.time = datetime(2026, 12, 11, 1, 0, 5, tzinfo=UTC)
    for _ in range(3):
        await bot.summary.check()
        bot.clock.time += timedelta(hours=1)
    assert len(bot.texts) == bot.views == 1
    assert bot.texts[0].startswith("📊")
    bot.clock.time = datetime(2026, 12, 12, 1, 0, 5, tzinfo=UTC)
    await bot.summary.check()
    assert len(bot.texts) == 2


@pytest.mark.parametrize(("hours", "sent"), [(5.9, True), (6, False), (23, False)])
async def test_a_late_summary_says_so_or_is_skipped(hours: float, sent: bool) -> None:
    bot = Bot()
    bot.clock.time = datetime(2026, 12, 11, 1, 0, tzinfo=UTC) + timedelta(hours=hours)
    await bot.summary.check()
    assert len(bot.texts) == int(sent)
    assert all(text.startswith("LATE:") for text in bot.texts)
    assert bot.store.setting("summary_skipped") == (None if sent else "2026-12-11")


async def test_a_summary_missed_while_paused_is_not_sent_later() -> None:
    bot = Bot()
    bot.clock.time = datetime(2026, 12, 11, 1, 1, tzinfo=UTC)
    await bot.command("pause", 1)
    await bot.summary.check()
    await bot.command("resume", 2)
    await bot.summary.check()
    assert bot.views == 0


async def test_a_failed_summary_waits_before_trying_again() -> None:
    bot = Bot()
    calls = 0

    async def fail() -> MarketView:
        nonlocal calls
        calls += 1
        raise WorkerFailed("made up")

    async def fresh() -> FreshnessSummary:
        return FRESH

    summary = DailySummary(
        bot.store, bot.sender, CONFIG.telegram, fail, fresh, bot.clock.now
    )
    bot.clock.time = datetime(2026, 12, 11, 1, 0, tzinfo=UTC)
    with pytest.raises(WorkerFailed):
        await summary.check()
    await summary.check()
    assert calls == 1
    bot.clock.time += 10 * MINUTE
    with pytest.raises(WorkerFailed):
        await summary.check()
    assert bot.texts == []


# --- scan times -------------------------------------------------------------------

# T0 is 14:00 UTC, which isn't a 4h close. Scans only happen at 4h closes.
CLOSE = T0 + timedelta(hours=2)


class Scans:
    def __init__(self, *, on: bool = True, ready: bool = True) -> None:
        self.store, self.local = make_store(), Clock(CLOSE + MINUTE)
        self.ready = ready
        self.decision = CLOSE
        self.scans = 0
        self.published: list[ScanResult] = []

        async def server_time() -> datetime:
            return self.local.now()

        async def candles_ready(_: datetime) -> bool:
            return self.ready

        async def scan() -> ScanResult:
            self.scans += 1
            return ScanResult(self.decision)

        async def publish(result: ScanResult) -> int:
            self.published.append(result)
            return 0

        self.clock = ExchangeClock(server_time, self.local.now)
        config = enabled() if on else disabled()
        self.schedule = ScanSchedule(
            self.store, config, self.clock, candles_ready, scan, publish
        )


async def test_each_close_is_scanned_once() -> None:
    scans = Scans()
    await scans.clock.sync()
    for _ in range(3):
        await scans.schedule.check()
    assert scans.scans == len(scans.published) == 1
    assert "2026-12-10 16:00 UTC" in scans.store.setting("last_scan")


async def test_nothing_is_scanned_while_off_paused_or_without_exchange_time() -> None:
    off, paused, unsynced = Scans(on=False), Scans(), Scans()
    for scans in (off, paused):
        await scans.clock.sync()
    paused.store.save_setting("paused", True, CLOSE)
    for scans in (off, paused, unsynced):
        await scans.schedule.check()
        assert scans.scans == 0
    # A close that was missed while paused isn't scanned after /resume.
    paused.store.save_setting("paused", False, CLOSE)
    paused.store.save_setting("resumed_at", (CLOSE + 30 * timedelta(seconds=1)).isoformat(), CLOSE)
    await paused.schedule.check()
    assert paused.scans == 0


async def test_the_exchange_time_must_be_recent() -> None:
    scans = Scans()
    await scans.clock.sync()
    assert scans.clock.is_synced
    scans.local.time += 6 * MINUTE
    assert not scans.clock.is_synced


async def test_it_waits_for_the_collector_but_not_for_too_long() -> None:
    scans = Scans(ready=False)
    await scans.clock.sync()
    await scans.schedule.check()
    assert scans.scans == 0
    scans.local.time = CLOSE + 2 * MINUTE
    await scans.schedule.check()
    assert scans.scans == 1


async def test_a_late_start_waits_for_the_next_close() -> None:
    scans = Scans()
    await scans.clock.sync()
    scans.local.time = CLOSE + 3 * MINUTE
    await scans.schedule.check()
    assert scans.scans == 0


async def test_a_scan_of_another_time_is_never_published() -> None:
    scans = Scans()
    await scans.clock.sync()
    scans.decision = CLOSE + 15 * MINUTE
    await scans.schedule.check()
    assert scans.scans == 1
    assert scans.published == []
    assert "failed" in scans.store.setting("last_scan")


async def test_scans_only_happen_at_4h_closes() -> None:
    scans = Scans()
    scans.local.time = T0 + MINUTE  # 14:01, after a 15m close but not a 4h one
    await scans.clock.sync()
    await scans.schedule.check()
    assert scans.scans == 0
    scans.local.time = CLOSE + MINUTE
    await scans.clock.sync()
    await scans.schedule.check()
    assert scans.scans == 1


def recorded(scans: "Scans") -> dict[str, tuple[str, str]]:
    from signalbot.bot.store import scan_runs

    with scans.store.engine.connect() as connection:
        rows = connection.execute(scan_runs.select().order_by(scan_runs.c.slot)).all()
    return {f"{row.slot:%d %H:%M}": (row.status, row.detail) for row in rows}


async def test_every_4h_close_is_recorded_once() -> None:
    scans = Scans()
    await scans.clock.sync()
    await scans.schedule.check()
    await scans.schedule.check()
    assert list(recorded(scans).values())[0][0] == "done"
    assert len(recorded(scans)) == 1
    assert scans.store.scan_counts() == {"done": 1}


async def test_paused_and_late_closes_are_recorded() -> None:
    scans = Scans()
    await scans.clock.sync()
    scans.store.save_setting("paused", True, CLOSE)
    await scans.schedule.check()
    scans.store.save_setting("paused", False, CLOSE)
    scans.local.time = CLOSE + timedelta(hours=4, minutes=3)
    await scans.clock.sync()
    await scans.schedule.check()
    assert recorded(scans) == {
        "10 16:00": ("paused", "the bot was paused"),
        "10 20:00": ("missed", "the bot started too late"),
    }
    assert scans.scans == 0


async def test_closes_missed_while_the_bot_was_off_are_recorded_on_start() -> None:
    scans = Scans()
    await scans.clock.sync()
    assert scans.schedule.record_missed() == 0  # nothing before observation starts
    await scans.schedule.check()  # 16:00 is scanned
    # The bot stops, and starts again 13 hours later.
    scans.local.time = CLOSE + timedelta(hours=13)
    await scans.clock.sync()
    assert scans.schedule.record_missed() == 3
    found = recorded(scans)
    assert [found[slot][0] for slot in ("10 20:00", "11 00:00", "11 04:00")] == ["missed"] * 3
    assert found["10 20:00"][1] == "the bot wasn't running"
    assert scans.schedule.record_missed() == 0  # never twice


async def test_a_close_that_can_still_be_scanned_is_not_missed() -> None:
    scans = Scans()
    await scans.clock.sync()
    await scans.schedule.check()
    scans.local.time = CLOSE + timedelta(hours=4, minutes=1)
    await scans.clock.sync()
    assert scans.schedule.record_missed() == 0
    await scans.schedule.check()
    assert scans.scans == 2


def test_uptime_share() -> None:
    store = make_store()
    assert store.uptime_share(T0) is None
    first = store.start_uptime(T0)
    store.touch_uptime(first, T0 + timedelta(hours=1))
    second = store.start_uptime(T0 + timedelta(hours=3))
    store.touch_uptime(second, T0 + timedelta(hours=4))
    assert store.uptime_share(T0 + timedelta(hours=4)) == 0.5


async def test_errors_do_not_stop_the_bot_but_losing_the_lock_does() -> None:
    errors: list[Exception] = [RuntimeError("made up"), LockLost("made up")]
    calls = 0

    async def work() -> None:
        nonlocal calls
        calls += 1
        raise errors.pop(0)

    with pytest.raises(LockLost):
        await repeat("test", work, 0)
    assert calls == 2


# --- the scan process ----------------------------------------------------------------


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


async def test_the_process_returns_only_its_output() -> None:
    code = "import sys; print('log', file=sys.stderr); sys.stdout.write('result')"
    assert await run_process(python(code), 30) == b"result"


async def test_a_failed_process_gives_no_result() -> None:
    with pytest.raises(WorkerFailed, match="exit code 3"):
        await run_process(python("print('partial'); raise SystemExit(3)"), 30)


@pytest.mark.parametrize("cancel", [False, True], ids=["timeout", "bot stopped"])
async def test_a_slow_process_is_really_stopped(tmp_path: Path, cancel: bool) -> None:
    """It writes to a file until it's stopped."""
    file = tmp_path / "alive"
    code = (
        "import sys, time\n"
        "while True:\n"
        "    open(sys.argv[1], 'a').write('x')\n"
        "    time.sleep(0.05)\n"
    )
    work: Awaitable[bytes] = run_process([*python(code), str(file)], 30 if cancel else 2)
    if cancel:
        task = asyncio.ensure_future(work)
        # Wait for its first write, not just the file, so the check below is fair.
        while not file.exists() or file.stat().st_size == 0:
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        with pytest.raises(WorkerFailed, match="stopped after"):
            await work
    time.sleep(0.5)
    size = file.stat().st_size
    assert size > 0
    time.sleep(0.5)
    assert file.stat().st_size == size


def test_results_survive_being_sent_between_processes() -> None:
    result = ScanResult(T0, [candidate(), candidate(past_atr=None)], {"X": "old"})
    assert SCAN.validate_json(SCAN.dump_json(result)) == result
    assert VIEW.validate_json(VIEW.dump_json(VIEW_1)) == VIEW_1
