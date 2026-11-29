"""The live check must catch bad data using only what was known at the time."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from signalbot.marketdata.oi import LAG, OpenInterestHistory
from signalbot.marketdata.oi_check import (
    CLEAN_READINGS,
    CROSS_COIN,
    GAP,
    MIN_HISTORY,
    assess,
    run_checks,
)

START = datetime(2026, 1, 1, tzinfo=UTC)
M15 = timedelta(minutes=15)
M30 = timedelta(minutes=30)
DAYS = 8
EVENT = 250  # after the history needed to judge changes


def market(seed: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Normal OI (about 0.1% per reading) and candles with plenty of volume."""
    random = np.random.default_rng(seed)
    bars = DAYS * 96
    opens = pd.date_range(START - timedelta(days=1), periods=bars + 96, freq="15min")
    close = 100 * np.exp(np.cumsum(random.normal(0, 0.001, len(opens))))
    first = np.concatenate([[100.0], close[:-1]])
    candles = pd.DataFrame(
        {
            "open": first,
            "high": np.maximum(first, close) * 1.002,
            "low": np.minimum(first, close) * 0.998,
            "close": close,
            "volume": 20_000.0,
        },
        index=opens,
    )
    times = pd.date_range(START, periods=DAYS * 48, freq="30min")
    amount = 1_000_000 * np.exp(np.cumsum(random.normal(0, 0.001, len(times))))
    readings = pd.DataFrame(
        {"amount": amount, "value": amount * candles["open"].reindex(times).to_numpy()},
        index=times,
    )
    readings["source"] = "test"
    return readings, candles


def scale(readings: pd.DataFrame, rows: slice, factor: float) -> None:
    """Change amount and value by the same factor, so the price still looks right."""
    columns = readings.columns.get_indexer(["amount", "value"])
    readings.iloc[rows, columns] *= factor


def check(readings: pd.DataFrame, candles: pd.DataFrame, others: int = 0):
    coins = {"A": readings} | {f"N{i}": market(100 + i)[0] for i in range(others)}
    prices = {"A": candles} | {f"N{i}": market(100 + i)[1] for i in range(others)}
    return run_checks(coins, prices)["A"]


def test_normal_data_is_used_after_enough_history() -> None:
    readings, candles = market()
    result = check(readings, candles)
    # The first reading has no change. The next MIN_HISTORY can't be judged,
    # and then CLEAN_READINGS must be clean.
    ready = MIN_HISTORY + CLEAN_READINGS
    assert (result.states.iloc[:ready] != "").all()
    assert (result.states.iloc[ready:] == "").all()
    assert result.trusted_from.iloc[ready + 1 :].equals(
        pd.Series(readings.index[ready + 1 :], index=readings.index[ready + 1 :])
    )


@pytest.mark.parametrize("factor", [0.18, 1.61])  # sizes like those on 15 October
def test_fault_with_matching_price_is_blocked_and_never_used(factor: float) -> None:
    readings, candles = market()
    scale(readings, slice(EVENT, EVENT + 4), factor)
    result = check(readings, candles)
    # Blocked at the first bad reading, before anything shows it will reverse.
    assert result.states.iloc[EVENT - 1] == ""
    assert "volume" in result.states.iloc[EVENT]
    assert result.trusted_from.iloc[EVENT : EVENT + 4].isna().all()
    # It returns at EVENT + 4. That's a jump too, so 12 clean readings must follow.
    recovered = EVENT + 4 + CLEAN_READINGS
    assert (result.states.iloc[EVENT:recovered] != "").all()
    assert (result.states.iloc[recovered:] == "").all()


def test_new_level_is_accepted_later_but_never_retroactively() -> None:
    readings, candles = market()
    scale(readings, slice(EVENT, None), 1.5)
    result = check(readings, candles)
    confirmed = EVENT + CLEAN_READINGS
    assert (result.states.iloc[EVENT:confirmed] != "").all()
    assert result.states.iloc[confirmed] == ""
    assert (
        result.trusted_from.iloc[EVENT : confirmed + 1] == readings.index[confirmed]
    ).all()


def test_gradual_return_to_the_old_level_discards_the_bad_readings() -> None:
    readings, candles = market()
    # Each step back is small enough for the volume, so only the jump is flagged.
    for step, factor in enumerate((1.15, 1.12, 1.09, 1.06, 1.03)):
        scale(readings, slice(EVENT + step, EVENT + step + 1), factor)
    problems = assess(readings, candles)["problem"].iloc[EVENT:]
    assert problems.iloc[0] != ""
    assert (problems.iloc[1:] == "").all()

    result = check(readings, candles)
    returned = EVENT + 4  # back within 5%, and the first of 12 clean readings
    confirmed = returned + CLEAN_READINGS - 1
    assert result.trusted_from.iloc[EVENT:returned].isna().all()
    assert result.trusted_from.iloc[returned] == readings.index[confirmed]
    assert result.states.iloc[confirmed - 1] != ""
    assert result.states.iloc[confirmed] == ""


def test_bad_price_during_a_jump_does_not_hide_the_return() -> None:
    readings, candles = market()
    scale(readings, slice(EVENT, EVENT + 8), 1.15)
    # One wrong price, then OI returns in steps too small to be flagged.
    readings.iloc[EVENT + 2, readings.columns.get_loc("value")] *= 2
    for step, factor in enumerate((1.13, 1.10, 1.07, 1.04, 1.02)):
        scale(readings, slice(EVENT + 8 + step, EVENT + 9 + step), factor)
    result = check(readings, candles)
    assert result.trusted_from.iloc[EVENT : EVENT + 11].isna().all()


def test_missing_reading_restarts_the_count() -> None:
    readings, candles = market()
    scale(readings, slice(EVENT, None), 1.5)
    missing = EVENT + 6
    readings = readings.drop(readings.index[missing])
    result = check(readings, candles)
    # After the drop, position `missing` is the first reading after the gap.
    assert (result.states.iloc[EVENT : missing + CLEAN_READINGS - 1] != "").all()
    assert result.states.iloc[missing + CLEAN_READINGS - 1] == ""


def test_long_gap_blocks_until_confirmed() -> None:
    readings, candles = market()
    readings = readings.drop(readings.index[EVENT : EVENT + 2])  # 90 minutes apart
    result = check(readings, candles)
    assert result.states.iloc[EVENT - 1] == ""
    assert result.states.iloc[EVENT] == GAP
    assert result.states.iloc[EVENT + CLEAN_READINGS] == ""


@pytest.mark.parametrize("bad", [0.0, -1.0, None, float("inf")])
@pytest.mark.parametrize("column", ["amount", "value"])
def test_invalid_values_block_and_are_never_trusted(column: str, bad: float | None) -> None:
    readings, candles = market()
    readings[column] = readings[column].astype(object)
    readings.iloc[EVENT, readings.columns.get_loc(column)] = bad
    result = check(readings, candles)
    assert result.states.iloc[EVENT] == "missing, zero or negative value"
    assert pd.isna(result.trusted_from.iloc[EVENT])


def test_price_far_from_the_candles_is_never_trusted() -> None:
    readings, candles = market()
    readings.iloc[EVENT, readings.columns.get_loc("value")] *= 1.10
    result = check(readings, candles)
    assert "price" in result.states.iloc[EVENT]
    assert pd.isna(result.trusted_from.iloc[EVENT])


def test_extreme_change_with_volume_and_price_movement_is_allowed() -> None:
    """A real crash should stay usable unless several coins jump together."""
    readings, candles = market()
    scale(readings, slice(EVENT, None), 0.85)
    time = readings.index[EVENT]
    period = [time - M30, time - M15]
    candles.loc[period, "volume"] = 100_000.0
    candles.loc[period, "low"] *= 0.97
    assert (check(readings, candles).states.iloc[EVENT:] == "").all()


def test_same_change_without_price_movement_is_blocked() -> None:
    readings, candles = market()
    scale(readings, slice(EVENT, None), 0.85)
    time = readings.index[EVENT]
    # Enough volume to be possible, but prices barely move.
    candles.loc[[time - M30, time - M15], "volume"] = 100_000.0
    flat = candles.loc[time - M30, "open"]
    candles.loc[[time - M30, time - M15], ["open", "high", "low", "close"]] = flat
    assert "extreme change" in check(readings, candles).states.iloc[EVENT]


def test_small_change_larger_than_volume_is_blocked() -> None:
    readings, candles = market()
    scale(readings, slice(EVENT, None), 1.03)  # under 5%
    time = readings.index[EVENT]
    candles.loc[[time - M30, time - M15], "volume"] = 1_000.0
    assert "larger than the volume" in check(readings, candles).states.iloc[EVENT]


def test_missing_candle_blocks_instead_of_assuming_low_volume() -> None:
    readings, candles = market()
    result = check(readings, candles.drop(readings.index[EVENT] - M30))
    assert result.states.iloc[EVENT] != ""


@pytest.mark.parametrize(("coins", "blocked"), [(4, False), (5, True)])
def test_jumps_on_five_coins_block_every_coin(coins: int, blocked: bool) -> None:
    readings, candles = {}, {}
    for number in range(7):
        coin = f"C{number}"
        readings[coin], candles[coin] = market(number)
        if number < coins:
            scale(readings[coin], slice(EVENT, None), 0.85)
            time = readings[coin].index[EVENT]
            period = [time - M30, time - M15]
            # Volume and price support each change, so no coin is blocked alone.
            candles[coin].loc[period, "volume"] = 100_000.0
            candles[coin].loc[period, "low"] *= 0.97
    # This coin has no reading at the time, but must still be blocked.
    silent_time = readings["C6"].index[EVENT]
    readings["C6"] = readings["C6"].drop(silent_time)
    results = run_checks(readings, candles)
    for coin, result in results.items():
        if coin == "C6":
            assert (silent_time in result.states.index) == blocked
            assert (result.states.asof(silent_time) == CROSS_COIN) == blocked
        else:
            assert (result.states.iloc[EVENT] == CROSS_COIN) == blocked


def snapshots(readings, candles, times):
    end = max(times)
    history = OpenInterestHistory(readings, run_checks(readings, candles), end)
    return [history.as_of(coin, time) for coin in readings for time in times]


@pytest.mark.parametrize("offset", [0, 4, 13, 29])
@pytest.mark.parametrize("minutes", [0, 15])
def test_later_data_never_changes_earlier_results(offset: int, minutes: int) -> None:
    """Change, remove and add later readings and candles. Earlier results must match."""
    readings, candles = {}, {}
    for number in range(6):
        coin = f"C{number}"
        readings[coin], candles[coin] = market(number)
        scale(readings[coin], slice(EVENT, EVENT + 4), 0.3)
    t = readings["C0"].index[EVENT + offset].to_pydatetime() + timedelta(minutes=minutes)
    times = [t - M15 * step for step in range(0, 40, 3)]
    expected = snapshots(readings, candles, times)

    last_reading, last_open = pd.Timestamp(t - LAG), pd.Timestamp(t - M15)
    cut_readings = {coin: f[f.index <= last_reading] for coin, f in readings.items()}
    cut_candles = {coin: f[f.index <= last_open] for coin, f in candles.items()}
    assert snapshots(cut_readings, cut_candles, times) == expected

    changed_readings = {coin: f.copy() for coin, f in readings.items()}
    changed_candles = {coin: f.copy() for coin, f in candles.items()}
    for coin in readings:
        later = changed_readings[coin].index > last_reading
        changed_readings[coin].loc[later, ["amount", "value"]] *= 7
        later = changed_candles[coin].index > last_open
        changed_candles[coin].loc[later] *= 5
    assert snapshots(changed_readings, changed_candles, times) == expected


def test_the_later_data_test_can_fail() -> None:
    """Proves that changes before the cutoff are noticed."""
    readings, candles = market()
    t = readings.index[EVENT].to_pydatetime() + M15
    expected = snapshots({"A": readings}, {"A": candles}, [t])
    changed = readings.copy()
    changed.loc[changed.index[EVENT], ["amount", "value"]] *= 1.001
    assert snapshots({"A": changed}, {"A": candles}, [t]) != expected
