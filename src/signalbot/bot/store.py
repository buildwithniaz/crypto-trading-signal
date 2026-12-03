"""The bot's own tables: signals, events, messages, send attempts and settings.

Each change is saved in one transaction with the message about it. If the bot
stops at any point, neither can be saved without the other.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Connection,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator

from signalbot.bot.model import (
    ACTIVE,
    DataPoint,
    Event,
    Message,
    MessageStatus,
    Signal,
    Status,
    StoredSignal,
)
from signalbot.bot.promotion import Setup

if TYPE_CHECKING:
    from signalbot.bot.review import Review


class UtcDateTime(TypeDecorator[datetime]):
    """Always has a timezone, even in SQLite, which the tests use."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("times must have a timezone")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")
metadata = MetaData(schema="bot")

signals = Table(
    "signals",
    metadata,
    Column("id", Text, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("strategy", Text, nullable=False),
    Column("variant", Text, nullable=False),
    Column("timeframe", Text, nullable=False),
    Column("subject", Text, nullable=False),
    Column("decision_time", UtcDateTime, nullable=False),
    Column("valid_until", UtcDateTime, nullable=False),
    Column("labelled", Boolean, nullable=False),
    Column("regime", Text, nullable=False),
    Column("result", Text, nullable=False),
    Column("evidence", JSON_TYPE, nullable=False),
    Column("data", JSON_TYPE, nullable=False),
    Column("plan", JSON_TYPE, nullable=False),
    Column("status", Text, nullable=False),
    Column("state", JSON_TYPE, nullable=False),
    Column("reason", Text),
    Column("created_at", UtcDateTime, nullable=False),
    Column("updated_at", UtcDateTime, nullable=False),
    Column("message_key", Text),
    UniqueConstraint("strategy", "subject", "decision_time"),
)
signal_events = Table(
    "signal_events",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("signal_id", Text, ForeignKey("bot.signals.id"), nullable=False),
    Column("event_key", Text, nullable=False),
    Column("type", Text, nullable=False),
    Column("at", UtcDateTime, nullable=False),
    Column("known_at", UtcDateTime, nullable=False),
    Column("price", Float),
    Column("source", Text),
    Column("details", JSON_TYPE, nullable=False),
    UniqueConstraint("signal_id", "event_key"),
)
messages = Table(
    "messages",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("key", Text, nullable=False, unique=True),
    Column("kind", Text, nullable=False),
    Column("signal_id", Text, ForeignKey("bot.signals.id")),
    Column("reply_to", Text),
    Column("text", Text, nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("expires_at", UtcDateTime),
    Column("created_at", UtcDateTime, nullable=False),
    Column("finished_at", UtcDateTime),
    Column("telegram_message_id", Integer),
)
send_attempts = Table(
    "send_attempts",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("message_id", Integer, ForeignKey("bot.messages.id"), nullable=False),
    Column("started_at", UtcDateTime, nullable=False),
    Column("finished_at", UtcDateTime),
    Column("outcome", Text),
    # Only the error's type. Some Telegram errors include the token.
    Column("error", Text),
)
reviews = Table(
    "reviews",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("signal_id", Text, ForeignKey("bot.signals.id"), nullable=False, unique=True),
    Column("requested_at", UtcDateTime, nullable=False),
    Column("finished_at", UtcDateTime, nullable=False),
    Column("status", Text, nullable=False),
    Column("decision", Text),
    Column("confidence", Integer),
    Column("reason", Text),
    Column("sources", JSON_TYPE, nullable=False),
    Column("prompt_sha256", Text, nullable=False),
    Column("details", JSON_TYPE, nullable=False),
)
scan_runs = Table(
    "scan_runs",
    metadata,
    Column("slot", UtcDateTime, primary_key=True),
    Column("status", Text, nullable=False),
    Column("detail", Text, nullable=False),
    Column("recorded_at", UtcDateTime, nullable=False),
)
uptime = Table(
    "uptime",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("started_at", UtcDateTime, nullable=False),
    Column("last_seen", UtcDateTime, nullable=False),
)
settings = Table(
    "settings",
    metadata,
    Column("name", Text, primary_key=True),
    Column("value", JSON_TYPE, nullable=False),
    Column("updated_at", UtcDateTime, nullable=False),
)


@dataclass(frozen=True)
class Claimed:
    message_id: int
    attempt_id: int


@dataclass(frozen=True)
class StoredMessage:
    id: int
    message: Message
    status: MessageStatus
    created_at: datetime
    finished_at: datetime | None
    telegram_message_id: int | None


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Store:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- signals ----------------------------------------------------------

    def add_signal(
        self,
        signal: Signal,
        status: Status,
        now: datetime,
        *,
        message: Message | None = None,
        reason: str | None = None,
        review: "Review | None" = None,
    ) -> bool:
        """False if this signal was already saved, in which case nothing changes."""
        with self.engine.begin() as connection:
            existing = connection.execute(
                select(signals.c.id).where(
                    (signals.c.id == signal.id)
                    | (
                        (signals.c.strategy == signal.setup.strategy)
                        & (signals.c.subject == signal.subject)
                        & (signals.c.decision_time == signal.decision_time)
                    )
                )
            ).first()
            if existing:
                return False
            connection.execute(
                insert(signals).values(
                    id=signal.id,
                    kind=signal.setup.kind,
                    strategy=signal.setup.strategy,
                    variant=signal.setup.variant,
                    timeframe=signal.timeframe,
                    subject=signal.subject,
                    decision_time=signal.decision_time,
                    valid_until=signal.valid_until,
                    labelled=signal.labelled,
                    regime=signal.regime,
                    result=signal.result,
                    evidence=list(signal.evidence),
                    data=[
                        asdict(point) | {"until": point.until.isoformat()}
                        for point in signal.data
                    ],
                    plan=signal.plan,
                    message_key=signal.message_key,
                    status=status,
                    state={},
                    reason=reason,
                    created_at=now,
                    updated_at=now,
                )
            )
            if review is not None:
                connection.execute(
                    insert(reviews).values(
                        signal_id=signal.id,
                        requested_at=review.requested_at,
                        finished_at=review.finished_at,
                        status=review.status,
                        decision=review.decision,
                        confidence=review.confidence,
                        reason=review.reason,
                        sources=list(review.sources),
                        prompt_sha256=review.prompt_sha256,
                        details=review.details,
                    )
                )
            if message:
                self._queue(connection, message, now)
        return True

    def review(self, signal_id: str) -> "Review | None":
        from signalbot.bot.review import Review

        with self.engine.connect() as connection:
            row = connection.execute(
                select(reviews).where(reviews.c.signal_id == signal_id)
            ).first()
        if row is None:
            return None
        return Review(
            row.status, row.requested_at, row.finished_at, row.prompt_sha256,
            row.decision, row.confidence, row.reason, tuple(row.sources), row.details,
        )

    def decisions(self) -> dict[str, str | None]:
        """Each reviewed signal's decision: CONFIRM, VETO or None (no review)."""
        query = select(reviews.c.signal_id, reviews.c.decision)
        with self.engine.connect() as connection:
            return {row.signal_id: row.decision for row in connection.execute(query)}

    # --- scans and uptime -------------------------------------------------

    def record_scan(self, slot: datetime, status: str, detail: str, now: datetime) -> bool:
        """Saved once for each 4h close, and never changed."""
        with self.engine.begin() as connection:
            if connection.execute(select(scan_runs.c.slot).where(scan_runs.c.slot == slot)).first():
                return False
            connection.execute(
                insert(scan_runs).values(slot=slot, status=status, detail=detail, recorded_at=now)
            )
        return True

    def last_scan_slot(self) -> datetime | None:
        with self.engine.connect() as connection:
            return connection.scalar(select(func.max(scan_runs.c.slot)))

    def scan_counts(self) -> dict[str, int]:
        query = select(scan_runs.c.status, func.count()).group_by(scan_runs.c.status)
        with self.engine.connect() as connection:
            return {status: count for status, count in connection.execute(query)}

    def start_uptime(self, now: datetime) -> int:
        with self.engine.begin() as connection:
            found = connection.execute(insert(uptime).values(started_at=now, last_seen=now))
            return found.inserted_primary_key[0]

    def touch_uptime(self, run: int, now: datetime) -> None:
        with self.engine.begin() as connection:
            connection.execute(update(uptime).where(uptime.c.id == run).values(last_seen=now))

    def uptime_share(self, now: datetime) -> float | None:
        """The share of time the bot was running since it first started."""
        with self.engine.connect() as connection:
            rows = connection.execute(select(uptime.c.started_at, uptime.c.last_seen)).all()
        if not rows:
            return None
        first = min(row.started_at for row in rows)
        if now <= first:
            return None
        running = sum((row.last_seen - row.started_at).total_seconds() for row in rows)
        return min(1.0, running / (now - first).total_seconds())

    def reviews_used(self, since: datetime) -> int:
        """How many times claude was run since this time, including failures."""
        query = select(reviews.c.details).where(reviews.c.requested_at >= since)
        with self.engine.connect() as connection:
            return sum(bool(row.details.get("called")) for row in connection.execute(query))

    def change_signal(
        self,
        signal_id: str,
        before: Status,
        after: Status,
        state: dict[str, Any],
        now: datetime,
        *,
        events: Iterable[Event] = (),
        outgoing: Iterable[Message] = (),
        reason: str | None = None,
    ) -> bool:
        """Save a change, its events and its messages together.

        Does nothing and returns False if the signal's status isn't `before`.
        """
        values: dict[str, Any] = {"status": after, "state": state, "updated_at": now}
        if reason is not None:
            values["reason"] = reason
        with self.engine.begin() as connection:
            changed = connection.execute(
                update(signals)
                .where(signals.c.id == signal_id, signals.c.status == before)
                .values(values)
            )
            if changed.rowcount != 1:
                return False
            for event in events:
                connection.execute(
                    insert(signal_events).values(
                        signal_id=signal_id,
                        event_key=event.key,
                        type=event.type,
                        at=event.at,
                        known_at=event.known_at,
                        price=event.price,
                        source=event.source,
                        details=event.details,
                    )
                )
            for message in outgoing:
                self._queue(connection, message, now)
        return True

    def signal(self, signal_id: str) -> StoredSignal | None:
        with self.engine.connect() as connection:
            row = connection.execute(select(signals).where(signals.c.id == signal_id)).first()
        return _stored_signal(row) if row else None

    def signals(self, statuses: Iterable[Status] = tuple(Status)) -> list[StoredSignal]:
        query = (
            select(signals)
            .where(signals.c.status.in_(list(statuses)))
            .order_by(signals.c.decision_time, signals.c.id)
        )
        with self.engine.connect() as connection:
            return [_stored_signal(row) for row in connection.execute(query)]

    def active(self) -> list[StoredSignal]:
        return self.signals(ACTIVE)

    def events(self, signal_id: str) -> list[Event]:
        query = (
            select(signal_events)
            .where(signal_events.c.signal_id == signal_id)
            .order_by(signal_events.c.id)
        )
        with self.engine.connect() as connection:
            return [
                Event(
                    row.event_key, row.type, row.at, row.known_at,
                    row.price, row.source, row.details,
                )
                for row in connection.execute(query)
            ]

    # --- messages ---------------------------------------------------------

    def queue(self, message: Message, now: datetime) -> bool:
        """False if a message with this key was already saved. It's never replaced."""
        with self.engine.begin() as connection:
            return self._queue(connection, message, now)

    def _queue(self, connection: Connection, message: Message, now: datetime) -> bool:
        if connection.execute(
            select(messages.c.id).where(messages.c.key == message.key)
        ).first():
            return False
        connection.execute(
            insert(messages).values(
                key=message.key,
                kind=message.kind,
                signal_id=message.signal_id,
                reply_to=message.reply_to,
                text=message.text,
                content_hash=content_hash(message.text),
                status=MessageStatus.QUEUED,
                expires_at=message.expires_at,
                created_at=now,
            )
        )
        return True

    def message(self, key: str) -> StoredMessage | None:
        with self.engine.connect() as connection:
            row = connection.execute(select(messages).where(messages.c.key == key)).first()
        if row is None:
            return None
        if content_hash(row.text) != row.content_hash:
            raise ValueError(f"the saved text of message {key} has changed")
        return StoredMessage(
            id=row.id,
            message=Message(
                row.key, row.kind, row.text, row.signal_id, row.reply_to, row.expires_at
            ),
            status=MessageStatus(row.status),
            created_at=row.created_at,
            finished_at=row.finished_at,
            telegram_message_id=row.telegram_message_id,
        )

    def queued(self) -> list[str]:
        query = (
            select(messages.c.key)
            .where(messages.c.status == MessageStatus.QUEUED)
            .order_by(messages.c.id)
        )
        with self.engine.connect() as connection:
            return list(connection.scalars(query))

    def claim(self, key: str, now: datetime) -> Claimed | None:
        """Save that we're about to send, before contacting Telegram.

        Only one caller can claim a queued message.
        """
        with self.engine.begin() as connection:
            changed = connection.execute(
                update(messages)
                .where(messages.c.key == key, messages.c.status == MessageStatus.QUEUED)
                .values(status=MessageStatus.SENDING)
            )
            if changed.rowcount != 1:
                return None
            message_id = connection.scalars(
                select(messages.c.id).where(messages.c.key == key)
            ).one()
            attempt = connection.execute(
                insert(send_attempts).values(message_id=message_id, started_at=now)
            )
            return Claimed(message_id, attempt.inserted_primary_key[0])

    def finish(
        self,
        claimed: Claimed,
        status: MessageStatus,
        outcome: str,
        now: datetime,
        *,
        telegram_message_id: int | None = None,
        error: str | None = None,
    ) -> None:
        done = status != MessageStatus.QUEUED
        with self.engine.begin() as connection:
            connection.execute(
                update(send_attempts)
                .where(send_attempts.c.id == claimed.attempt_id)
                .values(finished_at=now, outcome=outcome, error=error)
            )
            connection.execute(
                update(messages)
                .where(
                    messages.c.id == claimed.message_id,
                    messages.c.status == MessageStatus.SENDING,
                )
                .values(
                    status=status,
                    finished_at=now if done else None,
                    telegram_message_id=telegram_message_id,
                )
            )

    def give_up(self, key: str, status: MessageStatus, now: datetime) -> None:
        """Stop a message that definitely hasn't been sent."""
        with self.engine.begin() as connection:
            connection.execute(
                update(messages)
                .where(messages.c.key == key, messages.c.status == MessageStatus.QUEUED)
                .values(status=status, finished_at=now)
            )

    def expire_queued(self, kinds: Iterable[str], now: datetime) -> None:
        """Stop queued messages of these kinds. None of them has been sent."""
        with self.engine.begin() as connection:
            connection.execute(
                update(messages)
                .where(
                    messages.c.kind.in_(list(kinds)),
                    messages.c.status == MessageStatus.QUEUED,
                )
                .values(status=MessageStatus.EXPIRED, finished_at=now)
            )

    def recover_interrupted(self, now: datetime) -> int:
        """Only call this when the bot starts. How many sends were cut off.

        Those messages may have arrived, so they're never sent again.
        """
        with self.engine.begin() as connection:
            connection.execute(
                update(send_attempts)
                .where(send_attempts.c.finished_at.is_(None))
                .values(finished_at=now, outcome="unknown", error="interrupted")
            )
            return connection.execute(
                update(messages)
                .where(messages.c.status == MessageStatus.SENDING)
                .values(status=MessageStatus.UNCONFIRMED, finished_at=now)
            ).rowcount

    def message_counts(self) -> dict[str, int]:
        query = select(messages.c.status, func.count()).group_by(messages.c.status)
        with self.engine.connect() as connection:
            return {status: count for status, count in connection.execute(query)}

    def attempts(self, key: str) -> list[tuple[str | None, str | None]]:
        """Each attempt's outcome and error type, oldest first."""
        query = (
            select(send_attempts.c.outcome, send_attempts.c.error)
            .join(messages, messages.c.id == send_attempts.c.message_id)
            .where(messages.c.key == key)
            .order_by(send_attempts.c.id)
        )
        with self.engine.connect() as connection:
            return [(row.outcome, row.error) for row in connection.execute(query)]

    # --- settings ---------------------------------------------------------

    def setting(self, name: str, default: Any = None) -> Any:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(settings.c.value).where(settings.c.name == name)
            ).first()
        return row.value if row else default

    def save_setting(self, name: str, value: Any, now: datetime) -> None:
        with self.engine.begin() as connection:
            changed = connection.execute(
                update(settings)
                .where(settings.c.name == name)
                .values(value=value, updated_at=now)
            )
            if changed.rowcount == 0:
                connection.execute(
                    insert(settings).values(name=name, value=value, updated_at=now)
                )

    @property
    def paused(self) -> bool:
        return bool(self.setting("paused", False))


def _stored_signal(row: Any) -> StoredSignal:
    signal = Signal(
        id=row.id,
        setup=Setup(row.strategy, row.variant, row.kind),
        timeframe=row.timeframe,
        subject=row.subject,
        decision_time=row.decision_time,
        valid_until=row.valid_until,
        labelled=row.labelled,
        regime=row.regime,
        result=row.result,
        evidence=tuple(row.evidence),
        data=tuple(
            DataPoint(item["name"], datetime.fromisoformat(item["until"]), item["source"])
            for item in row.data
        ),
        plan=row.plan,
        message_key=row.message_key,
    )
    return StoredSignal(signal, Status(row.status), row.state, row.reason)
