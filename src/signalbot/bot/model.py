"""What every kind of signal and message has in common.

Nothing here assumes one coin, a target or a certain timeframe. Each kind keeps
its own details in `plan` and `state`. For example, a 4h signal can have no
target, and a weekly portfolio signal can hold coins and weights.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from signalbot.bot.promotion import Setup

MAX_MESSAGE = 4096  # Telegram's limit
DISCLAIMER = "Not financial advice."


class Status(StrEnum):
    QUEUED = "queued"  # saved, but not confirmed as sent
    WAITING = "waiting"  # sent, and waiting for entry
    OPEN = "open"
    CLOSED = "closed"
    CANCELLED = "cancelled"
    UNRESOLVED = "unresolved"  # its result couldn't be verified
    NOT_SENT = "not_sent"
    SKIPPED = "skipped"  # left out because of a limit, check or review


ACTIVE = (Status.QUEUED, Status.WAITING, Status.OPEN)


@dataclass(frozen=True)
class DataPoint:
    """When a signal's data was from, and where it came from."""

    name: str
    until: datetime
    source: str


@dataclass(frozen=True)
class Signal:
    id: str
    setup: Setup
    timeframe: str
    subject: str  # a coin, or a portfolio's name
    decision_time: datetime
    valid_until: datetime
    labelled: bool
    regime: str
    result: str  # its development result
    evidence: tuple[str, ...]
    data: tuple[DataPoint, ...]
    plan: dict[str, Any]
    # The message its updates reply to, if it isn't its own (such as a T6 rebalance).
    message_key: str | None = None


@dataclass(frozen=True)
class StoredSignal:
    signal: Signal
    status: Status
    state: dict[str, Any]
    reason: str | None


@dataclass(frozen=True)
class Event:
    key: str  # once per signal, such as "entry"
    type: str
    at: datetime  # when it happened
    known_at: datetime  # when we verified it
    price: float | None = None
    source: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


class MessageStatus(StrEnum):
    QUEUED = "queued"  # definitely not sent yet, so it's safe to send
    SENDING = "sending"
    SENT = "sent"
    UNCONFIRMED = "unconfirmed"  # it may have been sent, so it's never resent
    FAILED = "failed"  # refused by Telegram or blocked by us
    EXPIRED = "expired"


@dataclass(frozen=True)
class Message:
    key: str  # unique, so the same message can't be queued twice
    kind: str
    text: str
    signal_id: str | None = None
    reply_to: str | None = None  # the key of the message it replies to
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        # Telegram counts UTF-16 units, so an emoji can count as 2.
        if not 0 < len(self.text.encode("utf-16-le")) // 2 <= MAX_MESSAGE:
            raise ValueError(f"message {self.key} is empty or too long")
