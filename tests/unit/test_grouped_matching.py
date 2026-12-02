"""Grouped random entries for H1 and H3, as approved in commit 8800b9f."""

import random as shuffling
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from matched_before_grouping import matched_entries as old_matched_entries
from test_backtest import FREE
from test_round2_trades import (
    END,
    FOLDS,
    GRID,
    LISTS,
    choices,
    make_data,
    make_frame,
    run_matched,
    with_signals,
)

from signalbot.regime.classifier import Regime
from signalbot.research import matched
from signalbot.research.dataset import Dataset
from signalbot.research.matched import (
    GROUP_WINDOW,
    MIN_TIMES,
    STEP,
    common_shifts,
    group_shifts,
    make_groups,
    matched_entries,
)
from signalbot.research.slow_walkforward import allowed_rows, chosen_signals, margin, run_test
from signalbot.setups.base import LONG, SHORT
from signalbot.setups.slow import H1

HOUR = pd.Timedelta(hours=1)
EDGE = FOLDS[1].test.start


def fake(time: pd.Timestamp, symbol: str = "A", direction: int = LONG) -> SimpleNamespace:
    """Only what grouping may use: no row, price or result."""
    return SimpleNamespace(
        entry=SimpleNamespace(signal_time=time, symbol=symbol, direction=direction)
    )


def groups_of(*trades: SimpleNamespace) -> list[list[int]]:
    return make_groups(trades, FOLDS)  # type: ignore[arg-type]


# --- groups ------------------------------------------------------------------------------------


def test_groups_use_24_hours_from_the_first_signal_and_never_extend() -> None:
    first = FOLDS[0].test.start + 4 * HOUR
    assert GROUP_WINDOW == 24 * HOUR
    same = [fake(first, name) for name in "ABC"]
    assert groups_of(*same) == [[0, 1, 2]]
    assert groups_of(fake(first), fake(first + 20 * HOUR, "B")) == [[0, 1]]
    assert groups_of(fake(first), fake(first + 24 * HOUR, "B")) == [[0], [1]]
    # 20 hours after the first, then 40: the second doesn't extend the window.
    trades = [fake(first), fake(first + 20 * HOUR, "B"), fake(first + 40 * HOUR, "C")]
    assert groups_of(*trades) == [[0, 1], [2]]


def test_groups_never_cross_folds_and_mix_directions_and_coins() -> None:
    assert groups_of(fake(EDGE - 4 * HOUR), fake(EDGE, "B")) == [[0], [1]]
    mixed = [fake(EDGE, "A", LONG), fake(EDGE, "B", SHORT), fake(EDGE + 8 * HOUR, "A", LONG)]
    assert groups_of(*mixed) == [[0, 1, 2]]


def test_groups_are_ordered_by_time_and_dont_depend_on_the_input_order() -> None:
    first = FOLDS[0].test.start
    trades = [
        fake(first + hours * HOUR, name)
        for hours, name in [(0, "A"), (4, "B"), (30, "C"), (50, "A"), (60, "D"), (400, "E")]
    ]
    expected = [{0, 1}, {2, 3}, {4}, {5}]

    def as_trades(numbers: list[list[int]], order: list[int]) -> list[set[int]]:
        return [{order[n] for n in group} for group in numbers]

    assert [set(g) for g in groups_of(*trades)] == expected
    for seed in range(5):
        order = list(range(len(trades)))
        shuffling.Random(seed).shuffle(order)
        found = groups_of(*(trades[n] for n in order))
        assert as_trades(found, order) == expected


def test_results_never_change_the_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    """Grouping can't use R: changing every trade's result must give the same groups."""
    data = make_data({name: make_frame(n, 0.0001) for n, name in enumerate("ABC")})
    allowed = allowed_rows(data, LISTS)
    variant = H1.variants[3]
    last_entry = END - margin(H1)
    signals = chosen_signals(data, H1, allowed, choices(variant, variant), last_entry)
    trades = run_test(data, H1, signals, FOLDS, FREE).trades
    changed = [replace(t, gross=t.gross * -3 + 1, fees=0.0) for t in trades]
    assert make_groups(trades, FOLDS) == make_groups(changed, FOLDS)
    assert any(len(group) > 1 for group in make_groups(trades, FOLDS))


# --- shifts -----------------------------------------------------------------------------------


def test_shifts_put_every_trade_on_one_of_its_own_times() -> None:
    assert STEP == 16
    rows = [100, 132]  # 8 hours apart
    options = [{68, 100, 164, 196, 228}, {100, 132, 196, 228}]
    # 68 needs 100 for the second trade, 164 needs 196, 196 needs 228, 228 needs 260.
    np.testing.assert_array_equal(common_shifts(rows, options), [-32, 0, 64, 96])
    for shift in common_shifts(rows, options):
        assert all(row + shift in found for row, found in zip(rows, options, strict=True))
    assert len(common_shifts(rows, [{100}, {196}])) == 0
    np.testing.assert_array_equal(common_shifts([100], [{36, 100}]), [-64, 0])
    with pytest.raises(ValueError, match="4h steps"):
        common_shifts([100], [{100, 108}])


@pytest.mark.parametrize(("first", "wider"), [(29, True), (30, False)])
def test_too_few_shifts_widen_the_regime_for_the_whole_group(first: int, wider: bool) -> None:
    calls: list[bool] = []

    def possible(any_regime: bool) -> list[dict]:
        calls.append(any_regime)
        count = 40 if any_regime else first
        return [{16 * n: None for n in range(count)}, {16 * n + 32: None for n in range(count)}]

    shifts, found, widened = group_shifts([0, 32], possible)  # type: ignore[arg-type]
    assert widened is wider
    assert calls == ([False, True] if wider else [False])
    assert len(shifts) == (40 if wider else 30) and len(found) == 2
    assert MIN_TIMES == 30


# --- the whole method ---------------------------------------------------------------------------


def single_coin(regime_phase: bool = False) -> Dataset:
    """One coin, so every trade is in a group of its own."""
    data = make_data({"A": make_frame(5, 0.0001)})
    if not regime_phase:
        return data
    coin = data.coins["A"]
    first = int(GRID.get_indexer(coin.signals["H1", "10%"].index[:1])[0])
    regime = np.where(np.arange(len(GRID)) % 160 == first % 160, Regime.RANGE, Regime.TREND_UP)
    return Dataset(GRID, {"A": replace(coin, regime=regime.astype(int))})


@pytest.mark.parametrize("narrow", [False, True], ids=["normal", "wider regimes"])
def test_groups_of_one_give_exactly_the_old_results(narrow: bool) -> None:
    data = single_coin(narrow)
    allowed = allowed_rows(data, LISTS)
    variant = H1.variants[7]
    last_entry = END - margin(H1)
    signals = chosen_signals(data, H1, allowed, choices(variant, variant), last_entry)
    trades = run_test(data, H1, signals, FOLDS, FREE).trades
    assert len(trades) > 5
    assert list(trades) == sorted(trades, key=lambda t: t.entry.signal_time)
    options = ({f.name: variant for f in FOLDS}, allowed, FOLDS, last_entry, FREE)
    new = matched_entries(data, H1, trades, *options, runs=300, seed=4)
    old = old_matched_entries(data, H1, trades, *options, runs=300, seed=4)
    assert new.groups == len(trades) and new.largest_group == 1 and new.grouped_trades == 0
    assert new.expectancies == old.expectancies
    assert (new.p, new.lower_excess) == (old.p, old.lower_excess)
    assert (new.any_regime, new.unmatched) == (old.any_regime, old.unmatched)
    assert new.fewest_shifts == old.fewest_times
    assert new.highest_slippage == old.highest_slippage
    assert (new.any_regime > 0) is narrow


def test_every_trade_in_a_group_uses_the_same_shift_in_each_simulation() -> None:
    frames = {name: make_frame(n + 20, 0.0001) for n, name in enumerate("AB")}
    rows = np.arange(208, len(GRID) - 400, 160)
    data = with_signals(frames, {"A": rows, "B": rows + 16})  # 4 hours apart
    allowed = allowed_rows(data, LISTS)
    variant = H1.variants[1]
    last_entry = END - margin(H1)
    signals = chosen_signals(data, H1, allowed, choices(variant, variant), last_entry)
    trades = list(run_test(data, H1, signals, FOLDS, FREE).trades)
    groups = make_groups(trades, FOLDS)
    assert any(len(group) == 2 for group in groups)
    result = matched_entries(
        data, H1, trades, {f.name: variant for f in FOLDS}, allowed, FOLDS, last_entry, FREE,
        runs=100, seed=9,
    )  # fmt: skip
    # The same result by hand: one shift drawn for each group, used by all its trades.
    sums = np.zeros(100)
    for number, group in enumerate(groups):
        found = [
            matched._possible(
                data, data.coins[trades[n].entry.symbol], H1, trades[n],
                matched.fold_of(trades[n], FOLDS), variant,
                allowed[variant.top][trades[n].entry.symbol], last_entry, FREE, False,
            )
            for n in group
        ]  # fmt: skip
        shifts = common_shifts([trades[n].entry.row for n in group], found)
        assert len(shifts) >= MIN_TIMES
        picks = np.random.default_rng([9, number]).choice(len(shifts), size=100)
        for n, options in zip(group, found, strict=True):
            sums += np.array([options[trades[n].entry.row + s].r for s in shifts[picks]])
    np.testing.assert_allclose(result.expectancies, sums / len(trades), rtol=0, atol=1e-12)
    assert result.trades == len(trades) and len(result.expectancies) == 100
    again = matched_entries(
        data, H1, trades, {f.name: variant for f in FOLDS}, allowed, FOLDS, last_entry, FREE,
        runs=100, seed=9,
    )  # fmt: skip
    assert again == result


def test_grouped_random_averages_vary_more_when_coins_move_together() -> None:
    """Two coins with the same moves and signals: drawing them separately is too narrow."""
    frame = make_frame(31)
    frames = {"A": frame, "B": frame.copy()}
    rows = np.arange(208, len(GRID) - 400, 160)
    data = with_signals(frames, {"A": rows, "B": rows})
    allowed = allowed_rows(data, LISTS)
    variant = H1.variants[1]
    last_entry = END - margin(H1)
    signals = chosen_signals(data, H1, allowed, choices(variant, variant), last_entry)
    trades = run_test(data, H1, signals, FOLDS, FREE).trades
    options = ({f.name: variant for f in FOLDS}, allowed, FOLDS, last_entry, FREE)
    grouped = matched_entries(data, H1, trades, *options, runs=1000)
    separate = old_matched_entries(data, H1, trades, *options, runs=1000)
    assert grouped.grouped_trades == len(trades) == 2 * grouped.groups
    ratio = np.std(grouped.expectancies) / np.std(separate.expectancies)
    assert ratio > 1.25  # about √2 if both coins always match


def test_the_real_trades_shift_of_zero_is_always_possible(data_three: Dataset) -> None:
    result, trades = run_matched(data_three, number=3)
    assert result.unmatched == 0 and result.groups < len(trades)
    assert result.average_group == pytest.approx(len(trades) / result.groups)


@pytest.fixture(scope="module")
def data_three() -> Dataset:
    return make_data({name: make_frame(n, 0.0001) for n, name in enumerate("ABC")})
