"""Message texts, including for kinds of signal that don't exist yet."""

from datetime import timedelta

import pytest
from bot_helpers import (
    MINUTE,
    OWNER,
    T0,
    Clock,
    FakeTelegram,
    make_gate,
    make_signal,
    make_store,
)

from signalbot.bot.labels import LABEL, has_label
from signalbot.bot.model import MAX_MESSAGE, Event, Message, MessageStatus, Signal, Status
from signalbot.bot.promotion import Setup
from signalbot.bot.sender import Sender, TelegramTransport
from signalbot.bot.templates import duration_text, price_text, signal_message, update_message

FOUR_HOUR = make_signal(
    id="T-4h",
    setup=Setup("H1", "made-up", "single"),
    timeframe="4h",
    plan={"stop": 100.0, "target_r": None},
)
PORTFOLIO = make_signal(
    id="T-portfolio",
    setup=Setup("H2b", "made-up", "portfolio"),
    timeframe="1w",
    subject="H2b portfolio",
    valid_until=T0 + timedelta(days=1),
    plan={"weights": {"SOL/USDT:USDT": 1 / 6, "XRP/USDT:USDT": -1 / 6}},
)


def test_a_signal_has_everything_the_user_asked_for() -> None:
    message = signal_message(make_signal(), "SOL LONG", ["Stop: 98 (-1R)"])
    assert message.text.split("\n") == [
        LABEL,
        "SOL LONG",
        "Observation only: no buying or selling, and no real money.",
        "Development test: REJECTED (-0.096R)",
        "Timeframe: 1h · Regime: RANGE",
        "Stop: 98 (-1R)",
        "Entry valid until: 2026-12-10 14:15 UTC",
        "Evidence: 1h range breakout",
        "Data: candles to 2026-12-10 14:00 UTC (binanceusdm:rest)",
        "ID: T-20261210-1400-SOL-B1H",
        "Not financial advice.",
    ]
    assert message.expires_at == T0 + 15 * MINUTE


@pytest.mark.parametrize("minutes", [0, 3, 4])
def test_late_updates_say_so(minutes: int) -> None:
    event = Event("stop", "stop", T0, T0 + minutes * MINUTE, 98.0, "binanceusdm:1m")
    message = update_message(make_signal(), event, "Stop", ["Price: 98"], needs_label=True)
    assert has_label(message.text)
    assert ("LATE UPDATE: Stop" in message.text) == (minutes > 3)
    assert ("Verified: 2026-12-10 14:04 UTC" in message.text) == (minutes > 3)
    assert "Source: binanceusdm:1m" in message.text
    assert "Not financial advice." in message.text


@pytest.mark.parametrize("signal", [FOUR_HOUR, PORTFOLIO], ids=["4h", "portfolio"])
async def test_future_kinds_use_the_same_label_log_and_sending(signal: Signal) -> None:
    store, telegram, clock = make_store(), FakeTelegram(), Clock()
    sender = Sender(
        store, TelegramTransport(telegram.bot(), OWNER), make_gate(),
        now=clock.now, sleep=clock.sleep,
    )
    lines = [f"{coin}: {weight:+.1%}" for coin, weight in signal.plan.get("weights", {}).items()]
    message = signal_message(signal, signal.subject, lines)
    assert store.add_signal(signal, Status.QUEUED, T0, message=message)
    assert await sender.deliver(message.key) == MessageStatus.SENT
    event = Event("rebalanced", "rebalanced", T0, T0)
    update = update_message(signal, event, "Update", [], needs_label=True)
    assert store.change_signal(
        signal.id, Status.QUEUED, Status.OPEN, {"any": ["state"]}, T0,
        events=[event], outgoing=[update],
    )
    await sender.flush()
    assert len(telegram.sent) == 2
    assert all(has_label(item["text"]) for item in telegram.sent)
    saved = store.signal(signal.id)
    assert saved is not None
    assert saved.signal == signal
    assert saved.status == Status.OPEN
    assert store.events(signal.id) == [event]


def test_a_signal_change_is_saved_completely_or_not_at_all() -> None:
    store, signal = make_store(), make_signal()
    store.add_signal(signal, Status.WAITING, T0)
    event = Event("entry", "entry", T0, T0)
    update = update_message(signal, event, "Entry", [], needs_label=True)
    change = (signal.id, Status.WAITING, Status.OPEN, {}, T0)
    assert store.change_signal(*change, events=[event], outgoing=[update])
    # The status has already changed, so nothing is saved twice.
    assert not store.change_signal(*change, events=[event], outgoing=[update])
    assert store.queued() == [update.key]
    # A repeated event undoes the whole change.
    with pytest.raises(Exception, match="UNIQUE"):
        store.change_signal(
            signal.id, Status.OPEN, Status.CLOSED, {}, T0, events=[event]
        )
    assert store.signal(signal.id).status == Status.OPEN  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (97123.46, "97123.5"),
        (100.0, "100.000"),
        (0.00001234, "0.0000123400"),
        (1234567.0, "1234567"),
        (0.0, "unknown"),
        (float("nan"), "unknown"),
    ],
)
def test_prices_are_easy_to_read(value: float, text: str) -> None:
    assert price_text(value) == text


def test_durations() -> None:
    assert duration_text(timedelta(hours=24)) == "24h"
    assert duration_text(timedelta(minutes=15)) == "15 min"


def test_messages_must_fit_in_telegrams_limit() -> None:
    Message("a", "help", "x" * MAX_MESSAGE)
    for text in ("", "x" * (MAX_MESSAGE + 1), "🧪" * (MAX_MESSAGE // 2 + 1)):
        with pytest.raises(ValueError, match="empty or too long"):
            Message("a", "help", text)
