"""Messages are logged, retried only when that's safe, and never sent twice.

Only the network is faked. Errors go through the real Telegram library.
"""

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from bot_helpers import (
    MINUTE,
    OWNER,
    T0,
    TOKEN,
    Clock,
    FakeTelegram,
    error,
    make_gate,
    make_signal,
    make_store,
    ok,
)
from telegram.error import NetworkError, TimedOut

from signalbot.bot.labels import TEST_LABEL, LabelGate
from signalbot.bot.model import Event, Message, MessageStatus, Status
from signalbot.bot.promotion import Setup
from signalbot.bot.sender import MAX_ATTEMPTS, Sender, TelegramTransport
from signalbot.bot.store import Store, content_hash
from signalbot.bot.templates import signal_message, update_message

GATE = make_gate()
HELP = Message("command:1", "help", "Hello")


def caused(wrapper: Exception, cause: Exception) -> Exception:
    """The same way the library's own network code raises its errors."""
    wrapper.__cause__ = cause
    return wrapper


def setup(
    *responses: Any, gate: LabelGate = GATE, clock: Clock | None = None
) -> tuple[Store, FakeTelegram, Sender, Clock]:
    store, telegram, clock = make_store(), FakeTelegram(*responses), clock or Clock()
    transport = TelegramTransport(telegram.bot(), OWNER)
    sender = Sender(store, transport, gate, now=clock.now, sleep=clock.sleep)
    return store, telegram, sender, clock


# --- logging and duplicates -------------------------------------------------


async def test_a_sent_message_is_logged_in_full() -> None:
    store, telegram, sender, _ = setup(ok(77))
    signal = make_signal()
    message = signal_message(signal, "SOL LONG", ["Stop: 98"])
    assert store.add_signal(signal, Status.QUEUED, T0, message=message)
    assert await sender.deliver(message.key) == MessageStatus.SENT
    saved = store.message(message.key)
    assert saved is not None
    assert saved.message == message
    assert saved.message.signal_id == signal.id
    assert saved.telegram_message_id == 77
    assert saved.created_at == saved.finished_at == T0
    assert store.attempts(message.key) == [("sent", None)]
    assert len(content_hash(message.text)) == 64
    assert telegram.sent[0]["chat_id"] == OWNER
    assert telegram.sent[0]["text"] == message.text
    assert "parse_mode" not in telegram.sent[0]


async def test_the_attempt_is_saved_before_telegram_is_contacted() -> None:
    store, telegram, sender, _ = setup()
    store.queue(HELP, T0)
    seen = []
    telegram.before_reply = lambda: seen.append(
        (store.message(HELP.key).status, store.attempts(HELP.key))  # type: ignore[union-attr]
    )
    await sender.deliver(HELP.key)
    assert seen == [(MessageStatus.SENDING, [(None, None)])]


async def test_the_same_message_is_only_sent_once() -> None:
    store, telegram, sender, _ = setup()
    assert store.queue(HELP, T0)
    assert not store.queue(HELP, T0)
    # A different text can't replace it.
    assert not store.queue(Message(HELP.key, "help", "Other"), T0)
    await asyncio.gather(sender.deliver(HELP.key), sender.deliver(HELP.key), sender.flush())
    await sender.deliver(HELP.key)
    assert [item["text"] for item in telegram.sent] == ["Hello"]


def test_the_same_signal_is_only_saved_once() -> None:
    store = make_store()
    signal = make_signal()
    message = signal_message(signal, "SOL", [])
    assert store.add_signal(signal, Status.QUEUED, T0, message=message)
    assert not store.add_signal(signal, Status.QUEUED, T0, message=message)
    # The same strategy, coin and time, with another ID.
    assert not store.add_signal(make_signal(id="other"), Status.QUEUED, T0)
    assert store.queued() == [message.key]


async def test_only_one_caller_can_claim_a_message() -> None:
    store = make_store()
    store.queue(HELP, T0)
    assert store.claim(HELP.key, T0) is not None
    assert store.claim(HELP.key, T0) is None


async def test_a_changed_log_is_never_sent() -> None:
    store, telegram, sender, _ = setup()
    store.queue(HELP, T0)
    with store.engine.begin() as connection:
        connection.exec_driver_sql("UPDATE bot.messages SET text = 'changed'")
    with pytest.raises(ValueError, match="has changed"):
        await sender.deliver(HELP.key)
    assert telegram.sent == []


# --- retries ----------------------------------------------------------------


@pytest.mark.parametrize(
    "failure",
    [
        caused(NetworkError("x"), httpx.ConnectError("x")),
        caused(TimedOut(), httpx.ConnectTimeout("x")),
        caused(TimedOut(), httpx.PoolTimeout("x")),
    ],
    ids=["connect error", "connect timeout", "pool timeout"],
)
async def test_retries_when_it_was_definitely_not_sent(failure: Exception) -> None:
    store, telegram, sender, clock = setup(failure, failure, ok(5))
    store.queue(HELP, T0)
    assert await sender.deliver(HELP.key) == MessageStatus.SENT
    assert len(telegram.sent) == 3
    assert clock.sleeps == [1, 2]
    assert [outcome for outcome, _ in store.attempts(HELP.key)] == [
        "not_sent", "not_sent", "sent",
    ]


@pytest.mark.parametrize(
    "failure",
    [
        caused(TimedOut(), httpx.ReadTimeout("x")),
        caused(TimedOut(), httpx.WriteTimeout("x")),
        caused(NetworkError("x"), httpx.ReadError("x")),
        caused(NetworkError("x"), httpx.WriteError("x")),
        caused(NetworkError("x"), httpx.RemoteProtocolError("x")),
        NetworkError("x"),
        TimedOut(),
        RuntimeError("x"),
        error(500),
        error(502),
        error(504),
        error(429),  # with no wait time, it isn't a clear rate limit
    ],
    ids=str,
)
async def test_never_resends_when_it_may_have_arrived(failure: Any) -> None:
    store, telegram, sender, _ = setup(failure)
    store.queue(HELP, T0)
    assert await sender.deliver(HELP.key) == MessageStatus.UNCONFIRMED
    # Not even later, or after a restart.
    assert await sender.deliver(HELP.key) == MessageStatus.UNCONFIRMED
    await sender.flush()
    assert store.recover_interrupted(T0) == 0
    assert len(telegram.sent) == 1


async def test_waits_as_long_as_telegram_asks() -> None:
    store, telegram, sender, clock = setup(error(429, retry_after=12), ok(5))
    store.queue(HELP, T0)
    assert await sender.deliver(HELP.key) == MessageStatus.SENT
    assert clock.sleeps == [12]
    assert len(telegram.sent) == 2


async def test_a_long_rate_limit_holds_back_every_message() -> None:
    store, telegram, sender, clock = setup(error(429, retry_after=300))
    other = Message("command:2", "help", "Other")
    store.queue(HELP, T0)
    store.queue(other, T0)
    assert await sender.deliver(HELP.key) == MessageStatus.QUEUED
    assert await sender.deliver(other.key) == MessageStatus.QUEUED
    await sender.flush()
    assert len(telegram.sent) == 1
    assert clock.sleeps == []
    clock.time += 5 * MINUTE
    await sender.flush()
    assert [item["text"] for item in telegram.sent] == ["Hello", "Hello", "Other"]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409])
async def test_a_refused_message_is_not_retried(status: int) -> None:
    store, telegram, sender, _ = setup(error(status))
    store.queue(HELP, T0)
    assert await sender.deliver(HELP.key) == MessageStatus.FAILED
    await sender.flush()
    assert len(telegram.sent) == 1
    assert store.attempts(HELP.key)[0][0] == "rejected"


async def test_a_long_outage_keeps_the_message_and_the_order() -> None:
    failure = caused(NetworkError("x"), httpx.ConnectError("x"))
    store, telegram, sender, clock = setup(*[failure] * MAX_ATTEMPTS)
    store.queue(HELP, T0)
    store.queue(Message("command:2", "help", "Second"), T0)
    await sender.flush()
    assert [item["text"] for item in telegram.sent] == ["Hello"] * MAX_ATTEMPTS
    clock.time += MINUTE
    await sender.flush()
    assert [item["text"] for item in telegram.sent][-2:] == ["Hello", "Second"]


async def test_a_signal_expires_instead_of_arriving_late() -> None:
    failure = caused(NetworkError("x"), httpx.ConnectError("x"))
    clock = Clock()
    store, telegram, sender, _ = setup(*[failure] * MAX_ATTEMPTS, clock=clock)
    signal = make_signal()
    message = signal_message(signal, "SOL", [])
    store.add_signal(signal, Status.QUEUED, T0, message=message)
    assert await sender.deliver(message.key) == MessageStatus.QUEUED
    clock.time = signal.valid_until
    assert await sender.deliver(message.key) == MessageStatus.EXPIRED
    assert len(telegram.sent) == MAX_ATTEMPTS


# --- crashes ----------------------------------------------------------------


async def test_a_crash_during_a_send_is_never_resent() -> None:
    store, telegram, sender, _ = setup()
    store.queue(HELP, T0)
    store.claim(HELP.key, T0)  # then the bot stops
    assert store.recover_interrupted(T0 + MINUTE) == 1
    assert await sender.deliver(HELP.key) == MessageStatus.UNCONFIRMED
    await sender.flush()
    assert telegram.sent == []
    assert store.attempts(HELP.key) == [("unknown", "interrupted")]


async def test_stopping_the_bot_during_a_send_is_never_resent() -> None:
    store, telegram, sender, _ = setup(asyncio.CancelledError())
    store.queue(HELP, T0)
    with pytest.raises(asyncio.CancelledError):
        await sender.deliver(HELP.key)
    assert store.message(HELP.key).status == MessageStatus.UNCONFIRMED  # type: ignore[union-attr]
    await sender.flush()
    assert len(telegram.sent) == 1


async def test_a_crash_before_a_send_still_sends_it_once() -> None:
    store, telegram, sender, _ = setup()
    store.queue(HELP, T0)  # then the bot stops
    assert store.recover_interrupted(T0) == 0
    await sender.flush()
    await sender.flush()
    assert len(telegram.sent) == 1


# --- the label is checked again when sending --------------------------------


class ApprovingGate(LabelGate):
    """Pretends that every setup is fully approved."""

    def __init__(self) -> None: ...

    def needs_label(self, setup: Setup) -> bool:
        return False


def remove_label(text: str) -> str:
    return text.removeprefix(f"{TEST_LABEL}\n")


@pytest.mark.parametrize(
    "change",
    [remove_label, lambda text: remove_label(text) + f"\n{TEST_LABEL}"],
    ids=["missing", "not first"],
)
async def test_a_signal_without_its_label_is_never_sent(change: Callable[[str], str]) -> None:
    store, telegram, sender, _ = setup()
    signal = make_signal(labelled=False)  # its author got this wrong
    good = signal_message(make_signal(), "SOL", [])
    message = Message("bad", "signal", change(good.text), signal.id)
    store.add_signal(signal, Status.QUEUED, T0, message=message)
    assert await sender.deliver("bad") == MessageStatus.FAILED
    assert telegram.sent == []
    assert store.attempts("bad") == [("blocked", "the test label is missing")]


@pytest.mark.parametrize("kind", ["update", "open", "stats"])
async def test_other_messages_about_test_signals_need_it_too(kind: str) -> None:
    store, telegram, sender, _ = setup()
    signal = make_signal()
    store.add_signal(signal, Status.WAITING, T0)
    store.queue(Message("bad", kind, "No label", signal.id), T0)
    store.queue(Message("good", kind, f"{TEST_LABEL}\nText", signal.id), T0)
    await sender.flush()
    assert [item["text"] for item in telegram.sent] == [f"{TEST_LABEL}\nText"]


async def test_unknown_kinds_and_signals_are_blocked() -> None:
    store, telegram, sender, _ = setup()
    store.queue(Message("a", "signal", f"{TEST_LABEL}\nNo signal"), T0)
    store.queue(Message("b", "something", f"{TEST_LABEL}\nUnknown kind"), T0)
    await sender.flush()
    assert telegram.sent == []


async def test_a_signal_sent_as_a_test_keeps_its_label_if_approved_later() -> None:
    store, telegram, sender, _ = setup(gate=ApprovingGate())
    signal = make_signal()
    store.add_signal(signal, Status.WAITING, T0)
    store.queue(Message("bad", "update", "No label", signal.id), T0)
    assert await sender.deliver("bad") == MessageStatus.FAILED
    event = Event("entry", "entry", T0, T0)
    update = update_message(signal, event, "Entry reached", [], needs_label=False)
    store.queue(update, T0)
    assert await sender.deliver(update.key) == MessageStatus.SENT
    assert [item["text"].split("\n")[0] for item in telegram.sent] == [TEST_LABEL]


async def test_only_an_approved_setup_can_be_sent_without_it() -> None:
    signal = make_signal(labelled=False)
    message = signal_message(signal, "SOL", [])
    assert TEST_LABEL not in message.text
    for gate, expected in (
        (GATE, MessageStatus.FAILED),
        (ApprovingGate(), MessageStatus.SENT),
    ):
        store, _, sender, _ = setup(gate=gate)
        store.add_signal(signal, Status.QUEUED, T0, message=message)
        assert await sender.deliver(message.key) == expected


# --- replies and secrets ----------------------------------------------------


async def test_updates_reply_to_the_original_message() -> None:
    store, telegram, sender, _ = setup(ok(77))
    signal = make_signal()
    original = signal_message(signal, "SOL", [])
    store.add_signal(signal, Status.QUEUED, T0, message=original)
    event = Event("entry", "entry", T0, T0)
    store.queue(update_message(signal, event, "Entry reached", [], needs_label=True), T0)
    await sender.flush()
    reply = telegram.sent[1]["reply_parameters"]
    assert reply["message_id"] == 77
    assert reply["allow_sending_without_reply"] is True


async def test_an_update_is_still_sent_if_the_original_is_unconfirmed() -> None:
    store, telegram, sender, _ = setup(TimedOut())
    signal = make_signal()
    original = signal_message(signal, "SOL", [])
    store.add_signal(signal, Status.QUEUED, T0, message=original)
    event = Event("cancelled", "cancelled", T0, T0)
    store.queue(update_message(signal, event, "Cancelled", [], needs_label=True), T0)
    await sender.flush()
    assert len(telegram.sent) == 2
    assert "reply_parameters" not in telegram.sent[1]


async def test_errors_never_put_the_token_in_the_log(caplog: pytest.LogCaptureFixture) -> None:
    store, _, sender, _ = setup(
        caused(NetworkError(f"url/bot{TOKEN}/x"), httpx.ReadError(TOKEN))
    )
    store.queue(HELP, T0)
    with caplog.at_level(logging.DEBUG, logger="signalbot"):
        await sender.deliver(HELP.key)
    assert caplog.records
    assert TOKEN not in caplog.text
    assert store.attempts(HELP.key) == [("unknown", "NetworkError from ReadError")]
