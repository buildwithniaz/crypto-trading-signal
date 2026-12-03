"""Follows sent signals until they close.

Each kind of signal has its own follower. Single-coin signals are the only kind
so far. To add another, write its follower and add it to the tracker's list.
"""

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Protocol

from signalbot.bot import single
from signalbot.bot.labels import LabelGate
from signalbot.bot.model import Event, Message, MessageStatus, Status, StoredSignal
from signalbot.bot.prices import MINUTE, Exchange, PriceFeed, Unverified
from signalbot.bot.single import Plan, Settlement, State, Step
from signalbot.bot.store import Store
from signalbot.bot.templates import original_key, update_message
from signalbot.exchange.client import FundingData, InvalidData

log = logging.getLogger(__name__)

# If prices can't be verified for this long while the bot is running, the
# result is unresolved. Time when the bot is off doesn't count, so it always
# gets a chance to catch up.
MAX_UNVERIFIED = timedelta(hours=24)
# Settlements are never further apart than this.
MAX_FUNDING_INTERVAL = timedelta(hours=8)


class Follower(Protocol):
    """Checks one kind of signal after it's sent."""

    def sent_state(self, sent_at: datetime) -> dict: ...

    async def check(self, stored: StoredSignal) -> None: ...

    async def settle(self, stored: StoredSignal) -> None:
        """Finish a closed signal's result, if anything is still missing."""
        ...


class FundingExchange(Exchange, Protocol):
    async def funding(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[FundingData]: ...


class SingleFollower:
    def __init__(
        self,
        store: Store,
        gate: LabelGate,
        prices: PriceFeed,
        exchange: FundingExchange,
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._gate = gate
        self._prices = prices
        self._exchange = exchange
        self._now = now
        self._failing_since: dict[str, datetime] = {}

    def sent_state(self, sent_at: datetime) -> dict:
        return single.sent_state(sent_at).model_dump(mode="json")

    async def check(self, stored: StoredSignal) -> None:
        signal = stored.signal
        plan = Plan.model_validate(signal.plan)
        state = State.model_validate(stored.state)
        try:
            minutes = await self._prices.minutes(signal.subject, state.next_minute)
        except (Unverified, InvalidData) as error:
            log.warning("%s: no verified price: %s", signal.id, error)
            self._save(stored, self._not_verified(stored, state))
            return
        self._failing_since.pop(signal.id, None)
        self._save(stored, single.advance(signal, plan, stored.status, state, minutes))

    def _not_verified(self, stored: StoredSignal, state: State) -> Step | None:
        now, signal = self._now(), stored.signal
        if stored.status == Status.WAITING:
            if now > signal.valid_until + single.ENTRY_GRACE:
                return single.cancelled(state, "no verified entry price in time", now)
            return None
        since = self._failing_since.setdefault(signal.id, now)
        if now - since >= MAX_UNVERIFIED:
            return single.unresolved(state, "prices couldn't be verified", now)
        return None

    def _save(self, stored: StoredSignal, step: Step | None) -> None:
        if step is None:
            return
        state = step.state.model_dump(mode="json")
        if step.status == stored.status and state == stored.state:
            return
        signal = stored.signal
        needs_label = self._gate.needs_label(signal.setup)
        self._store.change_signal(
            signal.id,
            stored.status,
            step.status,
            state,
            self._now(),
            events=[item.event for item in step.updates],
            outgoing=[
                update_message(
                    signal, item.event, item.title, item.lines, needs_label=needs_label
                )
                for item in step.updates
            ],
            reason=step.reason,
        )

    async def settle(self, stored: StoredSignal) -> None:
        """Add funding once a later settlement shows that none can still be missing."""
        state = State.model_validate(stored.state)
        if state.net_r is not None:
            return
        symbol = stored.signal.subject
        start, end = single.funding_period(state)
        found = await self._exchange.funding(
            symbol,
            start - MAX_FUNDING_INTERVAL - MINUTE,
            min(self._now(), end + MAX_FUNDING_INTERVAL + MINUTE),
        )
        # Settlements can be a few milliseconds past the minute.
        rates = {_nearest_minute(item.timestamp): float(item.rate) for item in found}
        if not _complete(sorted(rates), start, end):
            return

        settlements = []
        for time, rate in sorted(rates.items()):
            if start <= time <= end:
                candles = await self._exchange.candles(symbol, "1m", time, time)
                if len(candles) != 1:
                    return  # try again later
                settlements.append(Settlement(time, rate, float(candles[0].open)))
        plan = Plan.model_validate(stored.signal.plan)
        final = single.with_funding(plan, state, settlements)
        now = self._now()
        event = Event(
            "funding", "funding", end, now, source=self._exchange.source,
            details={"settlements": len(settlements), "funding_r": final.funding_r},
        )
        self._store.change_signal(
            stored.signal.id, Status.CLOSED, Status.CLOSED,
            final.model_dump(mode="json"), now, events=[event],
        )


def _nearest_minute(moment: datetime) -> datetime:
    return (moment + timedelta(seconds=30)).replace(second=0, microsecond=0)


def _complete(times: list[datetime], start: datetime, end: datetime) -> bool:
    """Whether there's a settlement on both sides, with no gap over 8 hours."""
    if not times or times[0] > start or times[-1] <= end:
        return False
    gaps = (later - earlier for earlier, later in zip(times, times[1:], strict=False))
    return all(gap <= MAX_FUNDING_INTERVAL for gap in gaps)


class Tracker:
    def __init__(
        self,
        store: Store,
        gate: LabelGate,
        followers: Mapping[str, Follower],
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._gate = gate
        self._followers = followers
        self._now = now

    async def tick(self) -> None:
        """Check every signal. A problem with one doesn't stop the others."""
        self.reconcile()
        for stored in self._store.signals([Status.WAITING, Status.OPEN, Status.CLOSED]):
            follower = self._followers.get(stored.signal.setup.kind)
            if follower is None:
                log.error("%s: no follower for this kind of signal", stored.signal.id)
                continue
            try:
                if stored.status == Status.CLOSED:
                    await follower.settle(stored)
                else:
                    await follower.check(stored)
            except Exception as error:
                # The type only: some errors include a full URL.
                log.error("%s: check failed: %s", stored.signal.id, type(error).__name__)

    def reconcile(self) -> None:
        """Update each queued signal to match its message.

        This also finishes the job after a crash between sending and saving.
        """
        for stored in self._store.signals([Status.QUEUED]):
            signal = stored.signal
            message = self._store.message(original_key(signal))
            status = message.status if message else MessageStatus.FAILED
            follower = self._followers.get(signal.setup.kind)
            if status in (MessageStatus.QUEUED, MessageStatus.SENDING):
                continue
            if status == MessageStatus.SENT and message and message.finished_at and follower:
                self._store.change_signal(
                    signal.id, Status.QUEUED, Status.WAITING,
                    follower.sent_state(message.finished_at), self._now(),
                )
            elif status == MessageStatus.UNCONFIRMED:
                self._cancel_unconfirmed(stored)
            else:
                self._store.change_signal(
                    signal.id, Status.QUEUED, Status.NOT_SENT, {}, self._now(),
                    reason=f"its message was {status}",
                )

    def _cancel_unconfirmed(self, stored: StoredSignal) -> None:
        """It may have arrived, so say that it isn't being tracked."""
        signal, now = stored.signal, self._now()
        reason = "Telegram didn't confirm that the signal was delivered"
        event = Event("cancelled", "cancelled", now, now)
        message: Message = update_message(
            signal, event, "❌ Cancelled before entry", [f"Reason: {reason}"],
            needs_label=self._gate.needs_label(signal.setup),
        )
        self._store.change_signal(
            signal.id, Status.QUEUED, Status.CANCELLED, {}, now,
            events=[event], outgoing=[message], reason=reason,
        )
