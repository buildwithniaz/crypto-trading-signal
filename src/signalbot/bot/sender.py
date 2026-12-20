"""Sends saved messages, and never sends one twice.

Telegram can't recognise duplicates. So if a message might have arrived, it's
marked "unconfirmed" and never sent again. A retry is only allowed when the
earlier attempt definitely wasn't delivered.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol

import httpx
from telegram import Bot, LinkPreviewOptions, ReplyParameters
from telegram.error import (
    BadRequest,
    ChatMigrated,
    Conflict,
    Forbidden,
    InvalidToken,
    NetworkError,
    RetryAfter,
)

from signalbot.bot.labels import LabelGate, has_label
from signalbot.bot.model import Message, MessageStatus
from signalbot.bot.store import Store

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
BASE_DELAY = timedelta(seconds=1)
# For longer waits, the message stays queued and is tried again later.
MAX_WAIT = timedelta(seconds=30)

# These describe signals, so the signal decides whether they need the label.
SIGNAL_KINDS = frozenset({"signal", "update"})
# These can list several test signals, so they always need it.
LABELLED_KINDS = frozenset({"open", "stats", "rebalance"})
PLAIN_KINDS = frozenset({"summary", "help", "status", "pause", "resume"})


class Outcome(StrEnum):
    SENT = "sent"
    NOT_SENT = "not_sent"  # definitely not delivered, so it's safe to retry
    REJECTED = "rejected"  # Telegram refused it, so a retry wouldn't help
    UNKNOWN = "unknown"  # it may have been delivered
    BLOCKED = "blocked"  # we refused to send it


def classify(error: BaseException) -> Outcome:
    if isinstance(error, RetryAfter):
        return Outcome.NOT_SENT
    # Check these first: BadRequest is also a NetworkError.
    if isinstance(error, BadRequest | Forbidden | InvalidToken | ChatMigrated | Conflict):
        return Outcome.REJECTED
    # No connection was made, so nothing was sent. With other network errors,
    # such as timeouts and server errors, the message may have arrived.
    if isinstance(error, NetworkError) and isinstance(
        error.__cause__, httpx.ConnectError | httpx.ConnectTimeout | httpx.PoolTimeout
    ):
        return Outcome.NOT_SENT
    return Outcome.UNKNOWN


def retry_after(error: BaseException) -> timedelta | None:
    if not isinstance(error, RetryAfter):
        return None
    value = error.retry_after
    return value if isinstance(value, timedelta) else timedelta(seconds=value)


class Transport(Protocol):
    async def send(self, text: str, reply_to: int | None) -> int:
        """Send plain text, and return Telegram's message ID."""
        ...


class TelegramTransport:
    """Sends only to the owner's chat. Text is always plain, never HTML or Markdown."""

    def __init__(self, bot: Bot, chat_id: int) -> None:
        self._bot = bot
        self._chat_id = chat_id

    async def send(self, text: str, reply_to: int | None) -> int:
        reply = None
        if reply_to is not None:
            # If the original was deleted, the update still arrives.
            reply = ReplyParameters(reply_to, allow_sending_without_reply=True)
        message = await self._bot.send_message(
            self._chat_id,
            text,
            reply_parameters=reply,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
        return message.message_id


class Sender:
    def __init__(
        self,
        store: Store,
        transport: Transport,
        gate: LabelGate,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._store = store
        self._transport = transport
        self._gate = gate
        self._now = now
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._resume_at = datetime.min.replace(tzinfo=UTC)

    def busy(self) -> bool:
        """Whether a message is being sent right now."""
        return self._lock.locked()

    async def deliver(self, key: str) -> MessageStatus:
        """Try to send a queued message. Returns its status, which may still be queued."""
        async with self._lock:
            return await self._deliver(key)

    async def flush(self) -> None:
        """Send everything that's queued, oldest first.

        Stops if one can't be sent yet, so updates always arrive in order.
        """
        async with self._lock:
            for key in self._store.queued():
                if await self._deliver(key) == MessageStatus.QUEUED:
                    return

    async def _deliver(self, key: str) -> MessageStatus:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            wait = self._resume_at - self._now()
            if wait > MAX_WAIT:
                return self._status(key)
            if wait > timedelta():
                await self._sleep(wait.total_seconds())

            stored = self._store.message(key)
            if stored is None:
                raise KeyError(key)
            if stored.status != MessageStatus.QUEUED:
                return stored.status
            message = stored.message
            if message.expires_at is not None and self._now() >= message.expires_at:
                log.warning("message %s expired before it could be sent", key)
                self._store.give_up(key, MessageStatus.EXPIRED, self._now())
                return MessageStatus.EXPIRED
            outcome = await self._attempt(message, attempt)
            if outcome != Outcome.NOT_SENT:
                break
        return self._status(key)

    async def _attempt(self, message: Message, number: int) -> Outcome:
        claimed = self._store.claim(message.key, self._now())
        if claimed is None:
            return Outcome.BLOCKED  # already being sent, or finished

        # Checked again here, whatever the message's author decided.
        if why := self._blocked(message):
            log.error("blocked message %s: %s", message.key, why)
            self._store.finish(
                claimed, MessageStatus.FAILED, Outcome.BLOCKED, self._now(), error=why
            )
            return Outcome.BLOCKED

        try:
            sent_id = await self._transport.send(message.text, self._reply_id(message))
        except BaseException as error:
            # Includes being stopped partway through a send.
            outcome = classify(error)
            status = {
                Outcome.NOT_SENT: MessageStatus.QUEUED,
                Outcome.REJECTED: MessageStatus.FAILED,
            }.get(outcome, MessageStatus.UNCONFIRMED)
            # Never save or log the message: some errors include the token.
            name = type(error).__name__
            if error.__cause__ is not None:
                name += f" from {type(error.__cause__).__name__}"
            self._store.finish(claimed, status, outcome, self._now(), error=name)
            log.warning("message %s attempt %d: %s (%s)", message.key, number, outcome, name)
            if not isinstance(error, Exception):
                raise
            if outcome == Outcome.NOT_SENT:
                delay = retry_after(error) or BASE_DELAY * 2 ** (number - 1)
                self._resume_at = self._now() + delay
            return outcome

        self._store.finish(
            claimed,
            MessageStatus.SENT,
            Outcome.SENT,
            self._now(),
            telegram_message_id=sent_id,
        )
        return Outcome.SENT

    def _blocked(self, message: Message) -> str | None:
        if message.kind in SIGNAL_KINDS:
            stored = self._store.signal(message.signal_id) if message.signal_id else None
            if stored is None:
                return "it has no saved signal"
            signal = stored.signal
            # A signal sent as a test stays a test, even if it's approved later.
            needed = signal.labelled or self._gate.needs_label(signal.setup)
        elif message.kind in LABELLED_KINDS:
            needed = True
        elif message.kind in PLAIN_KINDS:
            needed = False
        else:
            return "unknown kind of message"
        if needed and not has_label(message.text):
            return "the test label is missing"
        return None

    def _reply_id(self, message: Message) -> int | None:
        original = self._store.message(message.reply_to) if message.reply_to else None
        return original.telegram_message_id if original else None

    def _status(self, key: str) -> MessageStatus:
        stored = self._store.message(key)
        if stored is None:
            raise KeyError(key)
        return stored.status
