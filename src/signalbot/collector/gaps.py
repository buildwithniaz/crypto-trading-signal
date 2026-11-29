"""Find missing readings and split work into pages. Never fills in values."""

from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta

from signalbot.db.repository import MissingRange


def missing_ranges(
    present: Iterable[datetime], first: datetime, last: datetime, step: timedelta
) -> list[MissingRange]:
    """Ranges missing from first to last, inclusive, including at either end."""
    if first > last:
        return []
    ranges: list[MissingRange] = []
    expected = first
    for timestamp in sorted({t for t in present if first <= t <= last}):
        if (timestamp - first) % step:
            continue  # not an expected time, so it can't fill a gap
        if timestamp > expected:
            ranges.append(
                MissingRange(expected, timestamp - step, (timestamp - expected) // step)
            )
        expected = timestamp + step
    if expected <= last:
        ranges.append(MissingRange(expected, last, (last - expected) // step + 1))
    return ranges


def pages(
    first: datetime, last: datetime, step: timedelta, size: int
) -> Iterator[tuple[datetime, datetime]]:
    """Split first..last, inclusive, into pages of at most size readings."""
    while first <= last:
        end = min(last, first + (size - 1) * step)
        yield first, end
        first = end + step
