"""Checks for wrong open interest values, which the time check can't find.

The time check uses value / amount. If both are wrong by the same factor, that
price still looks right. These checks use other evidence.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from signalbot.exchange.client import MarkPrice

M5 = timedelta(minutes=5)
DAY = timedelta(days=1)

# A reading's price must fit the mark-price range in the 5 minutes before and
# after it, with this much room. Using the range, not a single price, keeps
# real crash days in the data.
VALUE_TOLERANCE = Decimal("0.01")

# A reversing jump: more than 10% between neighbouring readings, then back to
# within 5% of where it started. Real moves can be sudden, but they rarely undo
# themselves on several coins at the same time. Faulty data does.
JUMP = Decimal("0.10")
RETURN = Decimal("0.05")
RETURN_WITHIN = timedelta(hours=6)
MAX_READING_GAP = timedelta(hours=1)
SHARED_START = timedelta(minutes=30)
# Raised from 3 after testing on real data: 3 coins reversed together in the real
# crash of 10-11 Oct 2025, which must stay. The 15 Oct 2026 fault affected 12.
MIN_COINS = 5


def value_matches_price(
    price: Decimal, taken_at: datetime, marks: Mapping[datetime, MarkPrice]
) -> bool:
    """False if the price doesn't fit, or there are no mark prices to check it with."""
    before, after = marks.get(taken_at - M5), marks.get(taken_at)
    if before is None or after is None:
        return False
    low = min(before.low, after.low) * (1 - VALUE_TOLERANCE)
    high = max(before.high, after.high) * (1 + VALUE_TOLERANCE)
    return low <= price <= high


@dataclass(frozen=True)
class Jump:
    start: datetime  # first changed reading
    end: datetime  # first reading back near the earlier level


def reversing_jumps(readings: Sequence[tuple[datetime, Decimal]]) -> list[Jump]:
    """Find sudden changes that undo themselves. Readings must be in time order."""
    found: list[Jump] = []
    index = 1
    while index < len(readings):
        previous_time, level = readings[index - 1]
        time, amount = readings[index]
        if time - previous_time <= MAX_READING_GAP and abs(amount / level - 1) > JUMP:
            back = index + 1
            while back < len(readings) and readings[back][0] - time <= RETURN_WITHIN:
                if abs(readings[back][1] / level - 1) < RETURN:
                    found.append(Jump(time, readings[back][0]))
                    index = back
                    break
                back += 1
        index += 1
    return found


def shared_jump_days(jumps: Mapping[str, Sequence[Jump]]) -> dict[date, str]:
    """Days when several coins' jumps start together and all reverse."""
    entries = sorted(
        ((jump.start, coin, jump) for coin, found in jumps.items() for jump in found),
        key=lambda entry: entry[:2],
    )
    counts: dict[date, tuple[int, datetime]] = {}
    for start, _, _ in entries:
        together = [entry for entry in entries if start <= entry[0] <= start + SHARED_START]
        coins = len({coin for _, coin, _ in together})
        if coins < MIN_COINS:
            continue
        for _, _, jump in together:
            day = jump.start.date()
            # Recovery at exactly 00:00 doesn't make the new day bad.
            while day <= (jump.end - timedelta(microseconds=1)).date():
                if coins > counts.get(day, (0, start))[0]:
                    counts[day] = (coins, start)
                day += DAY
    return {
        day: f"{coins} coins jumped together and reversed, from {start:%Y-%m-%d %H:%M}"
        for day, (coins, start) in sorted(counts.items())
    }
