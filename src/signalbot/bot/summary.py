"""The daily market summary. Information only: no setups, entries or advice."""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from signalbot.bot.model import Message
from signalbot.bot.sender import Sender
from signalbot.bot.single import coin_name
from signalbot.bot.store import Store
from signalbot.bot.templates import time_text
from signalbot.collector.scheduler import most_recent
from signalbot.config import TelegramConfig
from signalbot.scanner.market_view import FundingExtreme, MarketView

log = logging.getLogger(__name__)

LATE_AFTER = timedelta(minutes=10)
RETRY_DELAY = timedelta(minutes=10)


@dataclass(frozen=True)
class FreshnessSummary:
    time: datetime
    watchlist_fresh: bool
    counts: dict[str, tuple[int, int]]  # series -> (fresh, total)

    @property
    def all_fresh(self) -> bool:
        return (
            self.watchlist_fresh
            and bool(self.counts)
            and all(fresh == total for fresh, total in self.counts.values())
        )

    def lines(self) -> list[str]:
        if not self.counts:
            return ["no data"]
        return [
            f"{name}: {fresh}/{total} fresh" + ("" if fresh == total else " ⚠️ STALE")
            for name, (fresh, total) in self.counts.items()
        ]


def summary_text(view: MarketView, freshness: FreshnessSummary, *, late: bool) -> str:
    lines = [
        f"{'LATE: ' if late else ''}📊 Daily market summary",
        f"Data time: {time_text(view.time)} · Source: {view.source}",
        "",
    ]
    if view.btc_regime and view.btc_until:
        lines.append(
            f"BTC regime: {view.btc_regime} (4h candles to {time_text(view.btc_until)})"
        )
    else:
        lines.append("BTC regime: unavailable (missing or old data)")

    if view.watchlist and view.watchlist_as_of:
        age = time_text(view.watchlist_as_of) + ("" if view.watchlist_fresh else " ⚠️ STALE")
        coins = ", ".join(coin_name(symbol) for symbol in view.watchlist)
        lines += ["", f"Watchlist ({len(view.watchlist)}), {age}:", coins]
    else:
        lines += ["", "Watchlist: unavailable"]

    lines += [
        "",
        "Funding extremes: latest rate per 8h, compared with each coin's own previous 90 days",
        *_extremes("Top 10%", "higher", view.highest),
        *_extremes("Bottom 10%", "lower", view.lowest),
    ]
    if view.no_funding:
        coins = ", ".join(coin_name(symbol) for symbol in view.no_funding)
        lines.append(f"Unavailable (missing, overdue or too little history): {coins}")

    lines += ["", f"Data freshness at {time_text(freshness.time)}:", *freshness.lines()]
    lines += ["", "Information only. Not financial advice."]
    return "\n".join(lines)


def _extremes(title: str, word: str, found: Sequence[FundingExtreme]) -> list[str]:
    if not found:
        return [f"{title}: none"]
    return [f"{title}:"] + [
        f"  {coin_name(item.symbol)} {item.rate:+.4%} ({word} than {item.share:.0%}, "
        f"settled {item.settled:%d %b %H:%M})"
        for item in found
    ]


class DailySummary:
    def __init__(
        self,
        store: Store,
        sender: Sender,
        config: TelegramConfig,
        view: Callable[[], Awaitable[MarketView]],
        freshness: Callable[[], Awaitable[FreshnessSummary]],
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._sender = sender
        self._time = config.summary_time_utc
        self._max_delay = timedelta(hours=config.summary_max_delay_hours)
        self._view = view
        self._freshness = freshness
        self._now = now
        self._retry_at: datetime | None = None

    async def check(self) -> None:
        """Send today's summary if it's due, and only once."""
        now = self._now()
        due = most_recent(self._time, now)
        day = due.date().isoformat()
        key = f"summary:{day}"
        if self._store.message(key) or self._store.setting("summary_skipped") == day:
            return
        if self._store.paused:
            self._skip(day, "the bot is paused")
            return
        if now - due >= self._max_delay:
            self._skip(day, "it's too late to send it")
            return
        if self._retry_at and now < self._retry_at:
            return
        # If this fails, wait before trying again.
        self._retry_at = now + RETRY_DELAY
        view, freshness = await self._view(), await self._freshness()
        # Building it takes time, and /pause may have been used since.
        if self._store.paused:
            return
        now = self._now()
        text = summary_text(view, freshness, late=now - due > LATE_AFTER)
        self._store.queue(
            Message(key, "summary", text, expires_at=due + self._max_delay), now
        )
        await self._sender.deliver(key)

    def _skip(self, day: str, why: str) -> None:
        log.warning("summary for %s skipped: %s", day, why)
        self._store.save_setting("summary_skipped", day, self._now())
