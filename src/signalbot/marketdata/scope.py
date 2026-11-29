"""The holdout guard. Every reader needs a DataScope, which limits its dates.

This prevents accidents. It can't stop someone deliberately changing the code.
There's deliberately no way to open the holdout yet. Step 10 adds it, and only
after the user approves.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

HOLDOUT_START = datetime(2026, 9, 1, tzinfo=UTC)
HOLDOUT_END = datetime(2026, 11, 29, tzinfo=UTC)
# The live scanner may only ask about now, never a past time in the holdout.
MAX_CLOCK_DIFFERENCE = timedelta(minutes=5)


class HoldoutLocked(RuntimeError):
    """This request would read holdout data."""


@dataclass(frozen=True)
class DataScope:
    """Data may be read up to `end`. Use the functions below to create one."""

    purpose: Literal["development", "live"]
    end: datetime

    def __post_init__(self) -> None:
        # Checked here too, so creating one directly can't skip the limits.
        if self.end.tzinfo is None:
            raise ValueError("the end time must have a timezone")
        if self.purpose == "development":
            if self.end > HOLDOUT_START:
                raise HoldoutLocked(
                    f"{self.end.isoformat()} is after the holdout starts "
                    f"({HOLDOUT_START.isoformat()})"
                )
        elif self.purpose == "live":
            difference = abs(datetime.now(UTC) - self.end)
            if self.end < HOLDOUT_END or difference > MAX_CLOCK_DIFFERENCE:
                raise HoldoutLocked("live data can only be read for the current time")
        else:
            raise HoldoutLocked(f"unknown purpose: {self.purpose!r}")


def development_scope(end: datetime = HOLDOUT_START) -> DataScope:
    """For research and backtests. Never includes a bar or reading from the holdout."""
    return DataScope("development", end)


def live_scope(exchange_now: datetime) -> DataScope:
    """Only for the live scanner, which never calculates returns.

    Indicators need about 100 days of history, so this can read holdout candles
    to judge the current moment.
    """
    return DataScope("live", exchange_now)
