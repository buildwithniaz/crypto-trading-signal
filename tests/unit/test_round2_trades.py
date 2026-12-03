"""Round 2's exits, walk-forward rules and exactly matched random entries, in groups."""

import math
from collections import Counter
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from test_backtest import BOTH, COSTLY, DEFAULT, FREE, E, flip, make_coin, make_table, trade

from signalbot.backtest.engine import RunOptions, run_backtest
from signalbot.backtest.market import CoinMarket, build_market
from signalbot.backtest.trade import Entry, Trade, simulate
from signalbot.features.timeframes import BAR
from signalbot.marketdata.funding import empty_funding
from signalbot.regime.classifier import Regime
from signalbot.research import matched, slow_walkforward
from signalbot.research.dataset import CoinResearch, Dataset
from signalbot.research.matched import MatchedResult, matched_entries
from signalbot.research.metrics import Period
from signalbot.research.slow_walkforward import (
    SlowChoice,
    allowed_rows,
    choose,
    chosen_signals,
    margin,
    run_test,
    train_score,
    variant_signals,
)
from signalbot.research.walkforward import Fold, TrainScore
from signalbot.setups.base import LONG, SHORT, SIGNAL_COLUMNS
from signalbot.setups.slow import H1, H3, SlowVariant, slow_columns

# --- exits --------------------------------------------------------------------------------

# E is row 200, at 02:00. Rows 208, 224 and 240 are the next 4h boundaries.
FIRST, SECOND, THIRD = 208, 224, 240


def trail(
    coin: CoinMarket, direction: int, distance: float = 3.0, config=FREE, **changes  # noqa: ANN001
) -> Trade:
    values = {
        "symbol": "A", "direction": direction, "signal_time": coin.times[E], "row": E,
        "quantity": 10.0, "risk": 30.0, "stop": flip(97, direction), "target_r": math.inf,
        "time_stop_bars": 1000, "equity": 10_000.0,
    }  # fmt: skip
    return simulate(config, coin, Entry(**(values | changes)), distance)


def test_the_test_rows_are_4h_boundaries() -> None:
    coin = make_coin()
    for row in (FIRST, SECOND, THIRD):
        assert coin.times[row].hour % 4 == 0 and coin.times[row].minute == 0
    assert coin.times[E].hour % 4 != 0


@BOTH
def test_a_new_stop_never_applies_to_the_bar_that_set_it(direction: int) -> None:
    # This bar's low is below the stop its own close sets (102).
    bars = {FIRST: (100, 105, 100, 105), FIRST + 1: (105, 105, 103, 105)}
    result = trail(make_coin(bars, direction), direction)
    assert result.exit_row == FIRST + 2
    assert (result.exit_reason, result.exit_price) == ("stop", flip(100, direction))
    assert result.flags == ("gap past stop",)
    bars[FIRST + 1] = (105, 105, 102, 105)
    result = trail(make_coin(bars, direction), direction)
    assert (result.exit_row, result.exit_price) == (FIRST + 1, flip(102, direction))
    assert result.flags == ()
    # R still uses the first stop's risk.
    assert result.r == pytest.approx(20 / 30)


@BOTH
def test_the_stop_only_moves_at_4h_boundaries_and_never_back(direction: int) -> None:
    high = {row: (110.0, 110.0, 110.0, 110.0) for row in range(FIRST + 1, SECOND)}
    # Between boundaries, a much higher price doesn't move the stop.
    bars = {**high, SECOND: (110, 110, 100, 101), SECOND + 1: (101, 101, 98, 100)}
    result = trail(make_coin(bars, direction), direction)
    assert (result.exit_row, result.exit_price) == (SECOND + 1, flip(98, direction))
    # A lower close at a boundary doesn't move the stop back down.
    bars = {row: (104.0, 104.0, 104.0, 104.0) for row in range(FIRST, THIRD + 1)}
    bars[SECOND] = (104, 104, 102, 102)
    bars[THIRD] = (104, 104, 101, 104)
    result = trail(make_coin(bars, direction), direction)
    assert (result.exit_row, result.exit_price) == (THIRD, flip(101, direction))


@BOTH
def test_missing_and_untraded_boundary_closes_leave_the_stop_unchanged(direction: int) -> None:
    bars = {row: (105.0, 105.0, 105.0, 105.0) for row in range(E + 2, SECOND + 1)}
    bars[FIRST + 1] = (105.0, 105.0, 98.0, 105.0)
    # Normally, the first boundary moves the stop to 102, and this bar reaches it.
    normal = trail(make_coin(bars, direction), direction)
    assert (normal.exit_row, normal.exit_price) == (FIRST + 1, flip(102, direction))
    # Without that close, the stop stays at 97. The second boundary moves it to 102,
    # and the next bar opens past it, at 100.
    untraded = make_coin(bars, direction, volume={FIRST: 0.0})
    table = make_table(bars, direction)
    table.iloc[FIRST] = np.nan
    missing = build_market("A", table, empty_funding(), table.index)
    for coin in (untraded, missing):
        result = trail(coin, direction)
        assert (result.exit_row, result.exit_price) == (SECOND + 1, flip(100, direction))


@BOTH
def test_no_target_ever_fills_and_without_a_trail_nothing_changes(direction: int) -> None:
    coin = make_coin({E + 5: (100, 500, 100, 100)}, direction)
    result = trail(coin, direction, 0.0, time_stop_bars=50)
    assert (result.exit_reason, result.exit_row) == ("time", E + 50)
    for config in (FREE, COSTLY):
        normal = trade(coin, direction, config)
        entry = normal.entry
        assert simulate(config, coin, entry) == simulate(config, coin, entry, 0.0) == normal
    for bad in (-1.0, math.nan, math.inf):
        with pytest.raises(ValueError, match="trailing distance"):
            trail(coin, direction, bad)


@BOTH
def test_a_trade_closes_after_24_hours_without_trading(direction: int) -> None:
    volume = dict.fromkeys(range(E + 5, 400), 0.0)
    result = trail(make_coin(volume=volume), direction)
    assert (result.exit_reason, result.exit_row) == ("halted", E + 4 + 96)


@BOTH
def test_signal_columns_set_the_exits(direction: int) -> None:
    coin = make_coin({FIRST: (100, 106, 100, 106), FIRST + 1: (106, 106, 106, 106),
                      FIRST + 2: (106, 106, 103, 106)}, direction)  # fmt: skip

    def run(**columns: float):  # noqa: ANN202
        signal = pd.DataFrame(
            [{"direction": float(direction), "stop": flip(97, direction), "atr": 1.0, **columns}],
            index=[coin.times[E]],
        )
        options = RunOptions(1.5, pd.Timedelta("1h"), coin.times[0], coin.times[-1])
        return run_backtest({"A": signal}, {"A": coin}, FREE, options)

    # Without the columns, the round 1 limit of 2.5 ATR still applies.
    assert [s.reason for s in run().skipped] == ["stop too close or too far"]
    for planned in (2.4, 3.6):
        assert len(run(stop_atr=planned).skipped) == 1
    result = run(stop_atr=3.0, target_r=math.inf, hold_bars=30.0, trail_atr=0.0).trades[0]
    assert (result.exit_reason, result.exit_row) == ("time", E + 30)
    result = run(stop_atr=3.0, target_r=math.inf, hold_bars=30.0, trail_atr=3.0).trades[0]
    assert (result.exit_row, result.exit_price) == (FIRST + 2, flip(103, direction))
    assert result.exit_reason == "stop"


# --- walk-forward ------------------------------------------------------------------------------

DAY = pd.Timedelta(days=1)
START = pd.Timestamp("2024-01-01", tz="UTC")
END = START + 140 * DAY
GRID = pd.date_range(START, END, freq=BAR)
FOLDS = [
    Fold("1", Period(START, START + 60 * DAY), Period(START + 60 * DAY, START + 100 * DAY)),
    Fold("2", Period(START + 40 * DAY, START + 100 * DAY), Period(START + 100 * DAY, END)),
]
COINS = tuple("ABCDEFGHIJKLMNOPQRST")
LISTS = {date(2024, month, 1): COINS for month in range(1, 6)}
QUICK = replace(
    H1,
    time_stop=pd.Timedelta(hours=12),
    variants=tuple(replace(v, hold=pd.Timedelta(hours=12)) for v in H1.variants),
)


def make_frame(seed: int, drift: float = 0.0, common: np.ndarray | None = None) -> pd.DataFrame:
    random = np.random.default_rng(seed)
    steps = random.normal(drift, 0.002, len(GRID))
    if common is not None:
        steps = 0.3 * steps + common
    close = 100 * np.exp(np.cumsum(steps))
    first = np.concatenate([[100.0], close[:-1]])
    frame = pd.DataFrame(
        {
            "open": first,
            "high": np.maximum(first, close) * 1.001,
            "low": np.minimum(first, close) * 0.999,
            "close": close,
            "volume": 1e6,
        },
        index=GRID,
    )
    frame["true_range"] = frame["high"] - frame["low"]
    frame["atr14"] = 0.003 * frame["close"]
    return frame


def make_signals(frame: pd.DataFrame, rows: np.ndarray, direction: int) -> pd.DataFrame:
    price = frame["close"].to_numpy()[rows]
    atr = 0.01 * price
    signals = pd.DataFrame(0.0, index=GRID[rows], columns=list(SIGNAL_COLUMNS))
    signals["direction"] = float(direction)
    signals["price"], signals["atr"] = price, atr
    signals["stop"] = direction * (direction * price - 3 * atr)
    signals["regime"] = float(Regime.RANGE)
    return signals


def make_data(
    frames: dict[str, pd.DataFrame], every: int = 160, direction: int = LONG
) -> Dataset:
    """Signals at 4h closes, with different ones for each rule."""
    coins = {}
    for number, (name, frame) in enumerate(frames.items()):
        signals = {}
        for strategy in (H1, H3):
            for order, rule in enumerate(sorted({v.rule for v in strategy.variants})):
                rows = np.arange(208 + 16 * (number + 3 * order), len(GRID) - 10, every)
                signals[strategy.name, rule] = make_signals(frame, rows, direction)
        coins[name] = CoinResearch(
            market=build_market(name, frame, empty_funding(), GRID),
            regime=np.full(len(GRID), int(Regime.RANGE)),
            longs_blocked=np.zeros(len(GRID), dtype=bool),
            eligible=np.ones(len(GRID), dtype=bool),
            atr={"4h": 0.01 * frame["close"].to_numpy()},
            signals=signals,
        )
    return Dataset(GRID, coins)


@pytest.fixture(scope="module")
def data() -> Dataset:
    return make_data({name: make_frame(n, 0.0001) for n, name in enumerate("ABCK")})


def test_entries_stop_97_hours_before_the_end_for_h1_and_505_for_h3() -> None:
    assert margin(H1) == pd.Timedelta(hours=97)
    assert margin(H3) == pd.Timedelta(hours=505)


def test_top_10_means_the_first_10_ranks_of_that_months_list(data: Dataset) -> None:
    moved = tuple(reversed(COINS))
    lists = {**LISTS, date(2024, 3, 1): moved}
    allowed = allowed_rows(data, lists)
    march = np.asarray(GRID.month == 3)
    assert (allowed[10]["A"] == ~march).all()  # rank 20 in March
    assert (allowed[10]["K"] == march).all()  # rank 11, but rank 10 in March
    assert allowed[20]["K"].all()
    with pytest.raises(ValueError, match="at least"):
        allowed_rows(data, {**LISTS, date(2024, 3, 1): COINS[:19]})

    start, end = FOLDS[0].test.start, FOLDS[0].test.end
    found = variant_signals(data, H1, H1.variants[0], allowed, start, end)
    for name, table in found.items():
        rows = GRID.get_indexer(table.index)
        assert allowed[10][name][rows].all()
    more = variant_signals(data, H1, H1.variants[1], allowed, start, end)
    assert len(more["K"]) > len(found["K"])
    assert set(found["A"]["hold_bars"]) == {96}
    assert set(found["A"]["target_r"]) == {math.inf}


def test_training_never_uses_test_data_and_stops_early(data: Dataset) -> None:
    allowed = allowed_rows(data, LISTS)
    train = FOLDS[0].train
    score = train_score(data, H1, H1.variants[3], allowed, train, FREE)
    assert score.trades > 10
    changed = {}
    for number, name in enumerate(data.coins):
        frame = make_frame(number, 0.0001)
        later = frame.index > train.end
        frame.loc[later] = frame.loc[later] * 3
        changed[name] = frame
    other = make_data(changed)
    for variant in H1.variants:
        assert train_score(other, H1, variant, allowed, train, FREE) == train_score(
            data, H1, variant, allowed, train, FREE
        )


def test_a_late_training_trade_stops_the_code(
    data: Dataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(slow_walkforward, "margin", lambda _: pd.Timedelta(0))
    with pytest.raises(RuntimeError, match="after the training period"):
        train_score(data, H1, H1.variants[3], allowed_rows(data, LISTS), FOLDS[0].train, FREE)


def test_choose_uses_each_strategys_minimum_and_the_earlier_variant_for_ties() -> None:
    for strategy, minimum in ((H1, 30), (H3, 20)):
        def scores(*values: tuple[int, float | None]) -> list[TrainScore]:
            rest = [(100, -1.0)] * (len(strategy.variants) - len(values))  # noqa: B023
            return [
                TrainScore(v.name, *value)
                for v, value in zip(strategy.variants, [*values, *rest], strict=True)  # noqa: B023
            ]

        assert choose(strategy, scores((minimum, 0.1), (minimum, 0.1))) is strategy.variants[0]
        assert choose(strategy, scores((minimum, 0.1), (minimum, 0.2))) is strategy.variants[1]
        assert choose(strategy, scores((minimum - 1, 9), (minimum, 0.1))) is strategy.variants[1]
        assert choose(strategy, scores((99, 0.0), (99, -0.1), (0, None))) is None
        with pytest.raises(ValueError, match="order"):
            choose(strategy, scores()[::-1])


def choices(*variants: SlowVariant | None) -> list[SlowChoice]:
    return [SlowChoice(f, (), v) for f, v in zip(FOLDS, variants, strict=True)]


def test_trades_can_cross_into_the_next_fold_but_never_the_end(data: Dataset) -> None:
    allowed = allowed_rows(data, LISTS)
    last_entry = END - margin(H1)
    signals = chosen_signals(data, H1, allowed, choices(H1.variants[3], None), last_entry)
    times = pd.DatetimeIndex(sorted(t for table in signals.values() for t in table.index))
    # Entries continue until the first fold ends, and stop there if the next isn't traded.
    assert FOLDS[0].test.end - DAY < times[-1] < FOLDS[0].test.end
    result = run_test(data, H1, signals, FOLDS, FREE)
    crossing = [t for t in result.trades if t.exit_time > FOLDS[0].test.end]
    assert crossing
    assert result.equity.index[0] == FOLDS[0].test.start
    assert result.equity.index[-1] == END

    both = chosen_signals(data, H1, allowed, choices(H1.variants[1], H1.variants[3]), last_entry)
    latest = max(table.index[-1] for table in both.values())
    assert last_entry - 2 * DAY < latest < last_entry
    for delay in (0, 1):
        found = run_test(data, H1, both, FOLDS, FREE, entry_delay_bars=delay)
        assert max(data.times[t.settled_row] for t in found.trades) <= END
        for item in found.trades:
            first = item.entry.signal_time < FOLDS[0].test.end
            assert item.entry.time_stop_bars == (96 if first else 288)
            assert item.entry_time == item.entry.signal_time + delay * BAR


def test_signals_after_the_last_entry_or_without_exit_rules_are_refused(data: Dataset) -> None:
    allowed = allowed_rows(data, LISTS)
    late = variant_signals(data, H1, H1.variants[0], allowed, FOLDS[0].test.start, END)
    with pytest.raises(ValueError, match="last entry"):
        run_test(data, H1, late, FOLDS, FREE)
    good = chosen_signals(
        data, H1, allowed, choices(H1.variants[0], None), END - margin(H1)
    )
    plain = {name: table.drop(columns="stop_atr") for name, table in good.items()}
    with pytest.raises(ValueError, match="exit rules"):
        run_test(data, H1, plain, FOLDS, FREE)


# --- matched random entries -----------------------------------------------------------------------


def run_matched(
    data: Dataset, strategy=H1, number: int = 3, config=FREE, runs: int = 200, **options  # noqa: ANN001
) -> tuple[MatchedResult, tuple[Trade, ...]]:  # fmt: skip
    allowed = allowed_rows(data, LISTS)
    variant = strategy.variants[number]
    last_entry = END - margin(strategy)
    signals = chosen_signals(data, strategy, allowed, choices(variant, variant), last_entry)
    trades = run_test(data, strategy, signals, FOLDS, config).trades
    result = matched_entries(
        data, strategy, trades, {f.name: variant for f in FOLDS}, allowed, FOLDS, last_entry,
        config, runs=runs, **options,
    )  # fmt: skip
    return result, trades


def capture(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Trade, dict[int, Trade], bool]]:
    real, seen = matched._possible, []

    def spy(*arguments):  # noqa: ANN002, ANN202
        found = real(*arguments)
        seen.append((arguments[3], found, arguments[-1]))
        return found

    monkeypatch.setattr(matched, "_possible", spy)
    return seen


@pytest.mark.parametrize("direction", [LONG, SHORT])
@pytest.mark.parametrize("strategy", [H1, H3], ids=["H1", "H3"])
def test_every_simulation_has_exactly_the_same_trades_even_with_tight_costs(
    strategy, direction: int, monkeypatch: pytest.MonkeyPatch  # noqa: ANN001
) -> None:
    frames = {name: make_frame(n, 0.0001 * direction) for n, name in enumerate("ABC")}
    # Low volume at some times makes many entries fail the cost rule.
    for number, frame in enumerate(frames.values()):
        rows = np.random.default_rng(number).random(len(GRID) // 960 + 1) < 0.7
        frame["volume"] = np.where(np.repeat(rows, 960)[: len(GRID)], 1e6, 40.0)
    data = make_data(frames, direction=direction)
    seen = capture(monkeypatch)
    tight = DEFAULT.model_copy(update={"max_cost_r": 0.075})
    # These signals have 3 ATR stops, so H3 needs a 3 ATR variant.
    number = 1 if strategy is H1 else 0
    result, trades = run_matched(data, strategy, number, tight, runs=50)
    assert result.trades == len(trades) >= 5
    assert len(result.expectancies) == 50
    assert result.unmatched == 0
    # Each trade is searched once, and again if its group needed any regime.
    assert sum(not wide for _, _, wide in seen) == len(trades)
    assert (sum(wide for _, _, wide in seen) > 0) == (result.any_regime > 0)
    possible = sum(len(found) for _, found, _ in seen)
    everything = sum(
        int((pd.date_range(f.start, min(f.end, END - margin(strategy)), freq="4h",
                           inclusive="left")).size)
        for real, _, _ in seen
        for f in [next(x.test for x in FOLDS if x.test.start <= real.entry_time < x.test.end)]
    )  # fmt: skip
    assert 0 < possible < 0.9 * everything  # the cost rule really did reject some


def test_random_trades_share_the_real_trades_coin_fold_direction_regime_size_and_exits(
    data: Dataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    random = np.random.default_rng(3)
    blocks = random.choice([Regime.TREND_UP, Regime.RANGE, Regime.CHAOS], len(GRID) // 96 + 1)
    regime = np.repeat(blocks.astype(int), 96)[: len(GRID)]
    blocked = np.asarray(GRID.hour == 12)
    coins = {}
    for name, coin in data.coins.items():
        signals = {}
        for key, table in coin.signals.items():
            rows = GRID.get_indexer(table.index)
            keep = np.isin(regime[rows], [2, 4]) & ~blocked[rows]
            signals[key] = table[keep].assign(regime=regime[rows][keep].astype(float))
        coins[name] = replace(coin, regime=regime, longs_blocked=blocked, signals=signals)
    seen = capture(monkeypatch)
    result, trades = run_matched(Dataset(GRID, coins), number=3)
    # Grouped coins with different regimes can need the wider search, but not every group.
    assert 0 < result.any_regime < result.groups
    narrow = [(real, found) for real, found, wide in seen if not wide]
    assert Counter(id(t) for t, _ in narrow) == Counter(id(t) for t in trades)
    last_entry = END - margin(H1)
    for real, found, wide in seen:
        assert found[real.entry.row].r == real.r
        fold = next(f for f in FOLDS if f.test.start <= real.entry_time < f.test.end)
        for row, other in found.items():
            time = GRID[row]
            assert time.hour % 4 == 0 and time.minute == 0 and time.hour != 12
            assert fold.test.start <= time < min(fold.test.end, last_entry)
            if wide:
                assert regime[row] in {int(r) for r in H1.long_regimes}
            else:
                assert regime[row] == real.entry.context["regime"]
            assert other.entry.symbol == real.entry.symbol
            assert other.entry.direction == real.entry.direction
            assert other.entry.equity == real.entry.equity
            assert other.entry.time_stop_bars == real.entry.time_stop_bars
            price = data.coins[real.entry.symbol].market.close[row]
            assert abs(price - other.entry.stop) == pytest.approx(0.03 * price)


def test_matching_is_repeatable_and_more_runs_do_not_change_the_trades(data: Dataset) -> None:
    first, _ = run_matched(data)
    assert run_matched(data)[0] == first
    assert run_matched(data, seed=1)[0].expectancies != first.expectancies
    assert 1 / 201 <= first.p <= 1  # type: ignore[operator]


def test_too_few_times_widen_the_regime_and_then_fail_without_dropping_trades(
    data: Dataset,
) -> None:
    few = {
        name: replace(
            coin,
            regime=np.where(np.arange(len(GRID)) % 160 == int(
                GRID.get_indexer(coin.signals["H1", "10%"].index[:1])[0]) % 160,
                int(Regime.RANGE), int(Regime.TREND_UP)),
        )
        for name, coin in data.coins.items()
    }  # fmt: skip
    result, trades = run_matched(Dataset(GRID, few), number=7)
    assert result.any_regime == result.groups > 0
    assert (result.unmatched, result.trades) == (0, len(trades))
    assert result.p is not None and result.fewest_shifts >= 30

    chaos = {
        name: replace(
            coin, regime=np.where(coin.regime == int(Regime.RANGE), coin.regime, 1)
        )
        for name, coin in few.items()
    }
    result, trades = run_matched(Dataset(GRID, chaos), number=7)
    assert result.unmatched == result.groups > 0
    assert result.trades == len(trades) > 0  # no trade is dropped
    assert (result.p, result.lower_excess, result.expectancies) == (None, None, ())
    assert result.fewest_shifts < 30


def test_a_real_trade_must_match_its_own_random_entry(data: Dataset) -> None:
    allowed = allowed_rows(data, LISTS)
    last_entry = END - margin(H1)
    variant = H1.variants[3]
    signals = chosen_signals(data, H1, allowed, choices(variant, variant), last_entry)
    trades = run_test(data, H1, signals, FOLDS, FREE).trades
    wrong = [replace(trades[0], gross=trades[0].gross + 1), *trades[1:]]
    names = {f.name: variant for f in FOLDS}
    with pytest.raises(RuntimeError, match="its own random entry"):
        matched_entries(data, H1, wrong, names, allowed, FOLDS, last_entry, FREE, runs=10)
    with pytest.raises(ValueError, match="no trades"):
        matched_entries(data, H1, [], names, allowed, FOLDS, last_entry, FREE, runs=10)


def with_signals(
    frames: dict[str, pd.DataFrame], rows: dict[str, np.ndarray]
) -> Dataset:
    data = make_data(frames)
    coins = {
        name: replace(
            coin,
            signals={key: make_signals(frames[name], rows[name], LONG) for key in coin.signals},
        )
        for name, coin in data.coins.items()
    }
    return Dataset(GRID, coins)


def test_a_made_up_edge_is_found() -> None:
    """These signals cheat on purpose: they come just before price rises."""
    frames = {name: make_frame(n + 50) for n, name in enumerate("ABCDE")}
    rows = {}
    for name, frame in frames.items():
        close = frame["close"].to_numpy()
        times = np.arange(208, len(GRID) - 400, 16)
        rows[name] = times[close[times + 96] > 1.01 * close[times]]
    result, trades = run_matched(with_signals(frames, rows), number=1, runs=1000)
    assert len(trades) > 50
    assert result.p == 1 / 1001
    assert result.lower_excess > 0.05  # type: ignore[operator]


def test_one_lucky_time_cluster_does_not_pass_the_bootstrap() -> None:
    """All the gains come from one shared move, so the trades move together."""
    common = np.random.default_rng(8).normal(0, 0.002, len(GRID))
    jump = int(GRID.get_indexer([FOLDS[0].test.start + 10 * DAY])[0])
    common[jump + 1 : jump + 90] += 0.0012
    frames = {name: make_frame(n + 90, 0.0, common) for n, name in enumerate("ABCDE")}
    cluster = np.array([jump])
    result, trades = run_matched(
        with_signals(frames, dict.fromkeys(frames, cluster)), number=1, runs=1000
    )
    assert len({t.entry_time for t in trades}) == 1
    assert len(trades) == 3  # the limit in one direction
    assert (result.groups, result.largest_group, result.grouped_trades) == (1, 3, 3)
    assert result.p is not None
    # A 28-day block is often left out, so it can't be relied on.
    assert result.lower_excess is None
