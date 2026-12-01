"""A place for an optional review of each signal. It isn't built yet.

A later version could call `claude -p`. A review can only reject a signal or
add a note. It never sees the label decision, so it can't approve a setup or
remove its label.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

from signalbot.bot.model import Signal


@dataclass(frozen=True)
class Review:
    rejected: bool = False
    note: str | None = None


class Reviewer(Protocol):
    async def review(self, signal: Signal) -> Review:
        """If this raises an error, the signal is rejected."""
        ...


class NoReview:
    async def review(self, signal: Signal) -> Review:
        return Review()


def make_reviewer(mode: Literal["off"]) -> Reviewer:
    if mode != "off":
        raise ValueError(f"unknown review mode: {mode!r}")
    return NoReview()
