"""Message texts. Always plain text, so data can't change the formatting.

Each kind of signal supplies its own headline and levels. Everything else,
including the label, is the same for all of them.
"""

import math
from collections.abc import Sequence
from datetime import datetime, timedelta

from signalbot.bot.labels import LABEL
from signalbot.bot.model import DISCLAIMER, Event, Message, Signal

# An update sent this long after its event is marked as late.
LATE_AFTER = timedelta(minutes=3)
REVIEW = "Claude review"


def price_text(value: float) -> str:
    """About 6 digits, and never in scientific notation."""
    if not math.isfinite(value) or value <= 0:
        return "unknown"
    decimals = max(0, 5 - math.floor(math.log10(value)))
    return f"{value:.{decimals}f}"


def time_text(moment: datetime) -> str:
    return f"{moment:%Y-%m-%d %H:%M} UTC"


def r_text(value: float) -> str:
    return f"{value:+.2f}R"


def duration_text(value: timedelta) -> str:
    hours = value.total_seconds() / 3600
    return f"{hours:g}h" if hours >= 1 else f"{hours * 60:g} min"


def labelled(text: str, needed: bool) -> str:
    return f"{LABEL}\n{text}" if needed else text


def signal_key(signal_id: str) -> str:
    return f"signal:{signal_id}"


def original_key(signal: Signal) -> str:
    """The message a signal's updates reply to."""
    return signal.message_key or signal_key(signal.id)


def signal_message(signal: Signal, headline: str, levels: Sequence[str]) -> Message:
    lines = [
        headline,
        "Observation only: no buying or selling, and no real money.",
        f"Development test: {signal.result}",
        f"Timeframe: {signal.timeframe} · Regime: {signal.regime}",
        *levels,
        f"Entry valid until: {time_text(signal.valid_until)}",
        f"Evidence: {'; '.join(e for e in signal.evidence if not e.startswith(REVIEW))}",
        # Claude's review gets its own line, and is always one line.
        *(" ".join(e.split()) for e in signal.evidence if e.startswith(REVIEW)),
        "Data: "
        + "; ".join(
            f"{item.name} to {time_text(item.until)} ({item.source})" for item in signal.data
        ),
        f"ID: {signal.id}",
        DISCLAIMER,
    ]
    return Message(
        key=signal_key(signal.id),
        kind="signal",
        text=labelled("\n".join(lines), signal.labelled),
        signal_id=signal.id,
        # Never sent after its entry window.
        expires_at=signal.valid_until,
    )


def update_message(
    signal: Signal, event: Event, title: str, lines: Sequence[str], *, needs_label: bool
) -> Message:
    """A reply to the original signal.

    `needs_label` is the current check. A signal that was sent as a test always
    keeps its label.
    """
    late = event.known_at - event.at > LATE_AFTER
    if late:
        title = f"LATE UPDATE: {title}"
    text = [title, f"{signal.subject} · {signal.setup.strategy}", *lines]
    text.append(f"Time: {time_text(event.at)}")
    if late:
        text.append(f"Verified: {time_text(event.known_at)}")
    if event.source:
        text.append(f"Source: {event.source}")
    text += [f"ID: {signal.id}", DISCLAIMER]
    return Message(
        key=f"update:{signal.id}:{event.key}",
        kind="update",
        text=labelled("\n".join(text), signal.labelled or needs_label),
        signal_id=signal.id,
        reply_to=original_key(signal),
    )
