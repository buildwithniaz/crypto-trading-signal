from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from signalbot.collector.oi_quality import (
    M5,
    Jump,
    reversing_jumps,
    shared_jump_days,
    value_matches_price,
)
from signalbot.exchange.client import MarkPrice

T0 = datetime(2026, 10, 15, 9, 0, tzinfo=UTC)
M30 = timedelta(minutes=30)


def series(*amounts: float | None, start: datetime = T0) -> list[tuple[datetime, Decimal]]:
    return [
        (start + index * M30, Decimal(str(amount)))
        for index, amount in enumerate(amounts)
        if amount is not None
    ]


# --- value check ----------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "expected"),
    [("100", True), ("89.2", True), ("89.0", False), ("111", True), ("111.2", False)],
)
def test_price_must_fit_the_range_before_and_after(price: str, expected: bool) -> None:
    marks = {
        T0 - M5: MarkPrice(Decimal(100), Decimal(110), Decimal(95)),
        T0: MarkPrice(Decimal(98), Decimal(101), Decimal(90)),
    }
    assert value_matches_price(Decimal(price), T0, marks) is expected


def test_value_that_cannot_be_checked_fails() -> None:
    mark = MarkPrice(Decimal(100), Decimal(110), Decimal(90))
    assert not value_matches_price(Decimal(100), T0, {T0: mark})
    assert not value_matches_price(Decimal(100), T0, {T0 - M5: mark})


# --- reversing jumps ------------------------------------------------------


def test_finds_the_wld_pattern_from_15_october() -> None:
    # Real amounts in millions. 13:00, 14:00 and 14:30 are missing.
    readings = series(
        180.2, 178.7, 179.5, 49.9, 42.5, 35.4, 31.7, None, 178.8, None, None, 179.8,
        start=datetime(2026, 10, 15, 9, 30, tzinfo=UTC),
    )  # fmt: skip
    assert reversing_jumps(readings) == [
        Jump(
            datetime(2026, 10, 15, 11, 0, tzinfo=UTC),
            datetime(2026, 10, 15, 13, 30, tzinfo=UTC),
        )
    ]


@pytest.mark.parametrize("level", [156, 44])
def test_finds_jumps_up_and_down(level: float) -> None:
    assert reversing_jumps(series(100, level, 101)) == [Jump(T0 + M30, T0 + 2 * M30)]


@pytest.mark.parametrize(
    "amounts",
    [
        (100, 60, 60, 61, 62, 60),  # a real crash: it doesn't recover
        (100, 92, 85, 78, 85, 92, 100),  # gradual
        (100, 109, 100),  # too small
        (100, 80, 90, 94),  # only partly recovers
        (100,),
        (),
    ],
)
def test_other_moves_are_not_reversing_jumps(amounts: tuple) -> None:
    assert reversing_jumps(series(*amounts)) == []


def test_recovery_must_be_within_six_hours() -> None:
    assert len(reversing_jumps(series(100, *[50] * 12, 100))) == 1
    assert reversing_jumps(series(100, *[50] * 13, 100)) == []


def test_change_after_a_long_gap_is_not_a_sudden_jump() -> None:
    assert reversing_jumps(series(100, None, None, 50, 100)) == []


# --- across coins ---------------------------------------------------------


def jump(hours: float, length: float = 2.5) -> Jump:
    start = T0 + timedelta(hours=hours)
    return Jump(start, start + timedelta(hours=length))


def test_five_coins_together_exclude_the_day() -> None:
    jumps = {coin: [jump(2)] for coin in "ABCD"} | {"E": [jump(2.5)], "F": []}
    assert shared_jump_days(jumps) == {
        date(2026, 10, 15): "5 coins jumped together and reversed, from 2026-10-15 11:00"
    }


def test_real_crash_of_10_october_2025_is_kept() -> None:
    # Three coins reversed together during a real crash, and into the next day.
    crash = Jump(
        datetime(2025, 10, 10, 22, 0, tzinfo=UTC), datetime(2025, 10, 11, 0, 30, tzinfo=UTC)
    )
    assert shared_jump_days({coin: [crash] for coin in "ABC"}) == {}


@pytest.mark.parametrize(
    "jumps",
    [
        {coin: [jump(2)] for coin in "ABCD"},  # only four coins
        {coin: [jump(2 + i)] for i, coin in enumerate("ABCDE")},  # at different times
        {coin: [jump(2), jump(2.5)] for coin in "ABC"},  # each coin counts once
        {},
    ],
)
def test_fewer_coins_or_different_times_are_ignored(jumps: dict) -> None:
    assert shared_jump_days(jumps) == {}


def test_every_day_until_recovery_is_excluded() -> None:
    # Starts at 23:00. Recovering at exactly 00:00 leaves the new day usable.
    late = {coin: [jump(14, 1)] for coin in "ABCDE"}
    assert list(shared_jump_days(late)) == [date(2026, 10, 15)]
    longer = {coin: [jump(14, 1.5)] for coin in "ABCDE"}
    assert list(shared_jump_days(longer)) == [date(2026, 10, 15), date(2026, 10, 16)]


def test_market_wide_crash_without_recovery_is_kept() -> None:
    coins = {coin: reversing_jumps(series(100, 70, 68, 69, 66)) for coin in "ABCDEFGH"}
    assert shared_jump_days(coins) == {}
