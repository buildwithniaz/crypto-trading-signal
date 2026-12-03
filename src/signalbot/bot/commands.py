"""The owner's commands. Every reply is logged like any other message."""

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from signalbot.bot import single
from signalbot.bot.access import owner_only
from signalbot.bot.data import CollectorRun, collector_is_running
from signalbot.bot.model import ACTIVE, MAX_MESSAGE, Message, MessageStatus, StoredSignal
from signalbot.bot.sender import Sender
from signalbot.bot.single import Plan, State
from signalbot.bot.stats import stats_text
from signalbot.bot.store import Store
from signalbot.bot.summary import FreshnessSummary
from signalbot.bot.templates import labelled, price_text, time_text
from signalbot.config import TelegramConfig, TelegramSettings

log = logging.getLogger(__name__)

HELP = """Commands:
/help - show this list
/status - bot, collector and data freshness
/open - waiting and open signals
/stats - signal results
/pause - stop new signals and summaries (open signals still get updates)
/resume - start them again (missed signals are never sent)

No strategy has passed testing. Every signal is for observation only:
no buying or selling, and no real money.
This bot never places orders. Not financial advice."""


class Commands:
    def __init__(
        self,
        store: Store,
        sender: Sender,
        config: TelegramConfig,
        freshness: Callable[[], Awaitable[FreshnessSummary]],
        last_run: Callable[[], Awaitable[CollectorRun | None]],
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._sender = sender
        self._config = config
        self._freshness = freshness
        self._last_run = last_run
        self._now = now
        self.replies: dict[str, Callable[[], Awaitable[str]]] = {
            "help": self._help,
            "status": self._status,
            "open": self._open,
            "stats": self._stats,
            "pause": self._pause,
            "resume": self._resume,
        }

    async def handle(self, name: str, update_id: int) -> None:
        """Reply once, even if Telegram sends the same command again."""
        key = f"command:{update_id}"
        if self._store.message(key) is None:
            text = await self.replies[name]()
            self._store.queue(Message(key, name, text), self._now())
        await self._sender.deliver(key)

    async def _help(self) -> str:
        return HELP

    async def _pause(self) -> str:
        now = self._now()
        self._store.save_setting("paused", True, now)
        # Otherwise, these could be sent after the pause.
        self._store.expire_queued(("signal", "summary"), now)
        return (
            "⏸ Paused. There won't be any new signals or summaries, even after a restart.\n"
            "Open signals still get updates. Use /resume to start again."
        )

    async def _resume(self) -> str:
        now = self._now()
        if not self._store.paused:
            return "▶️ The bot isn't paused."
        # Saved first, so a missed signal can't be sent in between.
        self._store.save_setting("resumed_at", now.isoformat(), now)
        self._store.save_setting("paused", False, now)
        return "▶️ Resumed. Signals missed while paused won't be sent."

    async def _status(self) -> str:
        now = self._now()
        lines = [
            f"Status at {time_text(now)}",
            f"Bot: {'⏸ paused' if self._store.paused else '▶️ running'}",
            f"Scanning: {'on' if self._config.scanning_enabled else 'off (in the config)'}",
        ]
        if scan := self._store.setting("last_scan"):
            lines.append(f"Last scan: {scan}")
        try:
            run = await self._last_run()
            freshness = await self._freshness()
        except Exception as error:
            log.error("status check failed: %s", type(error).__name__)
            lines.append("Collector and data: ⚠️ couldn't be checked")
        else:
            running = collector_is_running(run, now)
            state = "running" if running else "⚠️ NOT RUNNING"
            if run:
                state += f" (last run {time_text(run.started_at)}, {run.status})"
            lines.append(f"Collector: {state}")
            lines.append(
                "Watchlist: " + ("fresh" if freshness.watchlist_fresh else "⚠️ STALE")
            )
            lines += freshness.lines()
            if not freshness.all_fresh:
                lines.append("Stale data means no signal.")
        counts = self._store.message_counts()
        lines.append(
            f"Messages: {counts.get(MessageStatus.SENT, 0)} sent, "
            f"{counts.get(MessageStatus.QUEUED, 0)} queued, "
            f"{counts.get(MessageStatus.FAILED, 0)} failed"
        )
        if unconfirmed := counts.get(MessageStatus.UNCONFIRMED, 0):
            lines.append(
                f"⚠️ Unconfirmed: {unconfirmed}. They may not have arrived, and won't be "
                "sent again."
            )
        return "\n".join(lines)

    async def _open(self) -> str:
        active = self._store.signals(ACTIVE)
        lines = [f"Waiting and open signals: {len(active)}"]
        for stored in active:
            lines += ["", *_describe(stored)]
        lines += ["", "Not financial advice."]
        return labelled("\n".join(lines), True)[: MAX_MESSAGE // 2]

    async def _stats(self) -> str:
        store = self._store
        text = stats_text(store.signals(), store.decisions(), store.scan_counts())
        share = store.uptime_share(self._now())
        if share is not None:
            text += f"\nBot running {share:.0%} of the time since it first started."
        return labelled(text, True)


def _describe(stored: StoredSignal) -> list[str]:
    signal = stored.signal
    lines = [f"{signal.id} ({stored.status})"]
    if signal.setup.kind != single.KIND:
        return [*lines, signal.subject]
    plan = Plan.model_validate(signal.plan)
    lines.append(single.headline(signal, plan))
    state = State.model_validate(stored.state) if stored.state else None
    if state and state.entry_price is not None and state.entry_time is not None:
        target = "none" if state.target is None else price_text(state.target)
        lines.append(
            f"Entry {price_text(state.entry_price)} · stop {price_text(plan.stop)} · "
            f"target {target}"
        )
        lines.append(f"Time limit: {time_text(state.entry_time + plan.time_limit)}")
        lines.append(f"Prices checked to: {time_text(state.next_minute)}")
    else:
        lines.append(f"Entry valid until: {time_text(signal.valid_until)}")
    return lines


def add_handlers(
    application: Application[Any, Any, Any, Any, Any, Any],
    commands: Commands,
    settings: TelegramSettings,
) -> None:
    """Only the owner's commands have handlers. Everything else is ignored."""
    owner = owner_only(settings)

    def make(name: str) -> Callable[[Update, ContextTypes.DEFAULT_TYPE], Awaitable[None]]:
        async def reply(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
            await commands.handle(name, update.update_id)

        return reply

    for name in commands.replies:
        application.add_handler(CommandHandler(name, make(name), filters=owner))
    application.add_handler(CommandHandler("start", make("help"), filters=owner))

    async def on_error(_: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        # The type only: some errors include the token.
        log.error("Telegram update failed: %s", type(context.error).__name__)

    application.add_error_handler(on_error)
