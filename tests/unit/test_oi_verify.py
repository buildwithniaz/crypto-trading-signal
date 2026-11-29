"""The shift check must never call a doubtful day clear."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from signalbot.collector.oi_verify import CANDIDATES, M5, classify_day
from signalbot.exchange.client import MarkPrice, OpenInterestData

DAY = datetime(2026, 5, 2, tzinfo=UTC)
LABELS = [DAY + i * M5 for i in range(288)]


def price(time: datetime) -> Decimal:
    """Jumps around every 5 minutes, but is always the same for a given time."""
    step = (time - DAY) // M5
    return Decimal(10_000 + (step * 7919) % 211)


def make_marks(function: Callable[[datetime], Decimal] = price) -> dict[datetime, MarkPrice]:
    marks = {}
    for i in range(-2, 290):
        start, end = function(DAY + i * M5), function(DAY + (i + 1) * M5)
        marks[DAY + i * M5] = MarkPrice(start, max(start, end), min(start, end))
    return marks


def make_readings(shift: Callable[[datetime], int], noise_bp: int = 0) -> list[OpenInterestData]:
    """shift gives how many 5-minute steps after its label each reading was taken."""
    amount = Decimal("123.5")
    readings = []
    for index, label in enumerate(LABELS):
        sign = 1 if index % 2 else -1
        taken_at = price(label + shift(label) * M5)
        factor = 1 + Decimal(sign * noise_bp) / 10_000
        readings.append(OpenInterestData(label, amount, amount * taken_at * factor))
    return readings


@pytest.mark.parametrize(
    ("steps", "result", "shift"), [(0, "0", timedelta()), (1, "5m", M5)]
)
def test_clear_days(steps: int, result: str, shift: timedelta) -> None:
    check = classify_day(DAY, make_readings(lambda _: steps), make_marks())
    assert (check.result, check.reason, check.shift) == (result, "clear", shift)
    assert check.readings == 288


@pytest.mark.parametrize("steps", [s for s in CANDIDATES if s not in (0, 1)])
def test_unexpected_shifts_are_unclear(steps: int) -> None:
    check = classify_day(DAY, make_readings(lambda _: steps), make_marks())
    assert (check.result, check.shift) == ("unclear", None)
    assert "unexpected shift" in check.reason


@pytest.mark.parametrize("steps", [-12, 3, 6, 12])
def test_shifts_outside_the_tested_range_are_unclear(steps: int) -> None:
    assert classify_day(DAY, make_readings(lambda _: steps), make_marks()).result == "unclear"


@pytest.mark.parametrize("change_at", [1, 2, 6, 12, 18, 22, 23])
@pytest.mark.parametrize(("before", "after"), [(0, 1), (1, 0)])
def test_change_during_the_day_is_unclear(change_at: int, before: int, after: int) -> None:
    readings = make_readings(lambda label: before if label.hour < change_at else after)
    assert classify_day(DAY, readings, make_marks()).result == "unclear"


@pytest.mark.parametrize("hour", [0, 9, 23])
def test_one_different_hour_is_unclear(hour: int) -> None:
    readings = make_readings(lambda label: 0 if label.hour == hour else 1)
    assert classify_day(DAY, readings, make_marks()).result == "unclear"


def test_flat_prices_prove_nothing() -> None:
    flat = [OpenInterestData(label, Decimal(2), Decimal(200)) for label in LABELS]
    check = classify_day(DAY, flat, make_marks(lambda _: Decimal(100)))
    assert check.result == "unclear"


def test_flat_prices_for_four_hours_are_unclear() -> None:
    def part_flat(time: datetime) -> Decimal:
        flat = DAY + timedelta(hours=7) <= time <= DAY + timedelta(hours=13)
        return Decimal(10_000) if flat else price(time)

    readings = [
        OpenInterestData(label, Decimal(1), part_flat(label + M5)) for label in LABELS
    ]
    check = classify_day(DAY, readings, make_marks(part_flat))
    assert check.result == "unclear"
    assert "08:00" in check.reason


def test_noisy_prices_are_unclear() -> None:
    assert (
        classify_day(DAY, make_readings(lambda _: 1, noise_bp=40), make_marks()).result
        == "unclear"
    )


def test_missing_readings_or_prices_are_unclear() -> None:
    readings = make_readings(lambda _: 1)
    assert classify_day(DAY, readings[:199], make_marks()).reason == "too few readings"
    assert classify_day(DAY, readings, {}).reason == "too few readings"
    assert classify_day(DAY, [], make_marks()).reason == "too few readings"
    # 240 readings is enough overall, but 04:00-08:00 is empty.
    holed = [r for r in readings if not 4 <= r.timestamp.hour < 8]
    assert classify_day(DAY, holed, make_marks()).reason == "too few readings from 04:00"


@pytest.mark.parametrize("index", [0, 137, 287])
@pytest.mark.parametrize("factor", ["1.07", "0.93"])
@pytest.mark.parametrize("steps", [0, 1])
def test_one_wrong_value_makes_the_day_unclear(index: int, factor: str, steps: int) -> None:
    # As on 2026-10-15: one TAO value was 7% too high, which the medians hid.
    readings = make_readings(lambda _: steps)
    bad = readings[index]
    readings[index] = OpenInterestData(bad.timestamp, bad.amount, bad.value * Decimal(factor))
    check = classify_day(DAY, readings, make_marks())
    assert check.result == "unclear"
    assert check.reason == f"value doesn't match the price at {bad.timestamp:%H:%M}"


def test_real_crash_within_the_price_range_stays_clear() -> None:
    crash = DAY + timedelta(hours=10)

    def crashing(time: datetime) -> Decimal:
        return price(time) * (Decimal("0.6") if time >= crash else 1)

    readings = [
        OpenInterestData(label, Decimal(1), crashing(label + M5)) for label in LABELS
    ]
    # One reading was taken partway through the 40% drop.
    index = LABELS.index(crash - 2 * M5)
    readings[index] = OpenInterestData(LABELS[index], Decimal(1), price(crash) * Decimal("0.8"))
    assert classify_day(DAY, readings, make_marks(crashing)).result == "5m"
