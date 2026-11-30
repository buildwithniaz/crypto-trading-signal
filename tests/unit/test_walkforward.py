"""Variants are chosen using only training data, and no trade crosses a period's end."""

from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from test_backtest import COSTLY, FREE

from signalbot.backtest.market import build_market
from signalbot.marketdata.funding import empty_funding
from signalbot.marketdata.oi import STATUS_CODES
from signalbot.marketdata.scope import HOLDOUT_START
from signalbot.regime.classifier import Regime
from signalbot.research.dataset import CoinResearch, Dataset, eligible_rows
from signalbot.research.metrics import Period
from signalbot.research.walkforward import (
    MARGIN,
    MIN_TRAIN_TRADES,
    Breakdown,
    Filter,
    Fold,
    FoldChoice,
    TrainScore,
    apply_filter,
    choose,
    chosen_signals,
    entries_in,
    final_training,
    make_folds,
    run_test,
    train_score,
)
from signalbot.setups.base import LONG, SHORT, SIGNAL_COLUMNS
from signalbot.setups.library import STRATEGIES

A = STRATEGIES["A-1h"]
BAR = pd.Timedelta(minutes=15)
DAY = pd.Timedelta(days=1)
START = pd.Timestamp("2024-01-01", tz="UTC")
TRAIN = Period(START, START + 40 * DAY)
TEST = Period(START + 40 * DAY, START + 60 * DAY)
FOLD = Fold("1", TRAIN, TEST)
GRID = pd.date_range(START, START + 61 * DAY, freq=BAR)


def table(seed: int, drift: float = 0.0) -> pd.DataFrame:
    random = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(random.normal(drift, 0.002, len(GRID))))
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
    frame["atr14"] = 0.01 * frame["close"]
    return frame


def make_signals(frame: pd.DataFrame, every: int, offset: int, direction: int = LONG):  # noqa: ANN201
    rows = np.arange(200 + offset, len(GRID) - 10, every)
    price = frame["close"].to_numpy()[rows]
    signals = pd.DataFrame(0.0, index=GRID[rows], columns=list(SIGNAL_COLUMNS))
    signals["direction"] = float(direction)
    signals["price"] = price
    signals["atr"] = 0.01 * price
    signals["stop"] = price - direction * 0.01 * price
    signals["regime"] = float(Regime.TREND_UP)
    return signals


def make_data(tables: dict[str, pd.DataFrame]) -> Dataset:
    """Each rule gets its own signals, so variants give different results."""
    coins = {}
    for name, frame in tables.items():
        signals = {
            (A.name, rule): make_signals(frame, 40, 11 * number)
            for number, rule in enumerate(("ema20", "ema50", "vwap"))
        }
        coins[name] = CoinResearch(
            market=build_market(name, frame, empty_funding(), GRID),
            regime=np.full(len(GRID), int(Regime.TREND_UP)),
            longs_blocked=np.zeros(len(GRID), dtype=bool),
            eligible=np.ones(len(GRID), dtype=bool),
            atr={"1h": 0.01 * frame["close"].to_numpy()},
            signals=signals,
        )
    return Dataset(GRID, coins)


@pytest.fixture(scope="module")
def data() -> Dataset:
    return make_data({"A": table(1, 0.0002), "B": table(2, 0.0002)})


# --- periods ------------------------------------------------------------------------


def test_folds_match_the_approved_plan() -> None:
    folds = make_folds()
    assert len(folds) == 12
    assert folds[0].train.start == pd.Timestamp("2023-03-01", tz="UTC")
    assert folds[0].test.start == pd.Timestamp("2023-09-01", tz="UTC")
    assert folds[-1].test.end == pd.Timestamp(HOLDOUT_START)
    for before, after in zip(folds, folds[1:], strict=False):
        assert before.test.end == after.test.start
        assert after.train.start == before.train.start + pd.DateOffset(months=3)
    for fold in folds:
        assert fold.train.end == fold.test.start
        assert fold.train.start + pd.DateOffset(months=6) == fold.train.end
        assert fold.test.start + pd.DateOffset(months=3) == fold.test.end
    final = final_training()
    assert (final.start, final.end) == (
        pd.Timestamp("2026-03-01", tz="UTC"),
        pd.Timestamp(HOLDOUT_START),
    )


def test_margin_covers_the_longest_trade_and_a_trading_halt() -> None:
    longest = max(strategy.time_stop for strategy in STRATEGIES.values())
    assert MARGIN >= longest + 24 * pd.Timedelta(hours=1) + 2 * BAR


def test_entries_stop_before_the_margin() -> None:
    times = [TEST.start - BAR, TEST.start, TEST.end - MARGIN - BAR, TEST.end - MARGIN]
    signals = pd.DataFrame({"x": 1.0}, index=pd.DatetimeIndex(times))
    assert list(entries_in(signals, TEST).index) == times[1:3]


def test_watchlists_apply_only_to_their_own_month() -> None:
    times = pd.DatetimeIndex(
        ["2023-12-31 23:45", "2024-01-01 00:00", "2024-01-31 23:45", "2024-02-01 00:00",
         "2025-01-10 00:00"],
        tz="UTC",
    )  # fmt: skip
    lists = {date(2024, 1, 1): ["X"], date(2024, 2, 1): ["Y"]}
    assert list(eligible_rows(times, "X", lists)) == [False, True, True, False, False]
    assert list(eligible_rows(times, "Y", lists)) == [False, False, False, True, False]


# --- choosing -------------------------------------------------------------------------


def scores(*values: tuple[int, float | None]) -> list[TrainScore]:
    return [
        TrainScore(variant.name, count, result)
        for variant, (count, result) in zip(A.variants, values, strict=True)
    ]


def test_choice_needs_enough_trades_and_a_positive_result() -> None:
    few = (MIN_TRAIN_TRADES - 1, 9.0)
    enough = (MIN_TRAIN_TRADES, 0.01)
    assert choose(A, scores(few, few, enough, few, few, few)) == A.variants[2]
    none = scores((99, 0.0), (99, -0.1), few, (0, None), (99, -1.0), (99, 0.0))
    assert choose(A, none) is None


def test_best_result_wins_and_ties_go_to_the_earlier_variant() -> None:
    best = scores((99, 0.1), (99, 0.3), (99, 0.2), (99, 0.3), (99, 0.0), (99, 0.1))
    assert choose(A, best) == A.variants[1]
    with pytest.raises(ValueError, match="order"):
        choose(A, list(reversed(best)))


def test_diagnostic_values_never_change_a_choice() -> None:
    original = scores((99, 0.1), (99, 0.3), (99, 0.2), (99, 0.3), (99, 0.0), (99, -0.1))
    none = scores(*[(99, -0.1)] * 6)
    for base, expected in ((original, A.variants[1]), (none, None)):
        for favourite in range(len(base)):
            for value in (-99.0, 0.0, 99.0, float("nan")):
                # Make one variant look great, or terrible, in every other way.
                changed = [
                    replace(score, breakdown=Breakdown(*[value if n == favourite else 0.1] * 5))
                    for n, score in enumerate(base)
                ]
                assert choose(A, changed) == expected


def test_training_breakdown_adds_up_and_comes_from_the_same_trades(data: Dataset) -> None:
    costs = COSTLY.model_copy(
        update={"slippage_base": 0.001, "slippage_atr_share": 0.0, "slippage_impact": 0.0}
    )
    score = train_score(data, A, A.variants[0], TRAIN, costs)
    found = score.breakdown
    assert found is not None and score.expectancy_r is not None
    assert found.gross_r > score.expectancy_r
    assert found.slippage_r > found.fees_r > 0
    net = found.gross_r - found.slippage_r - found.fees_r + found.funding_r
    assert net == pytest.approx(score.expectancy_r, abs=1e-12)
    assert found.highest_slippage == pytest.approx(0.001)
    # Without trades, there's nothing to average. It isn't zero.
    empty = train_score(data, A, A.variants[0], TRAIN, costs, lambda _, table: table.iloc[:0])
    assert (empty.trades, empty.expectancy_r, empty.breakdown) == (0, None, None)


def all_scores(data: Dataset) -> list[TrainScore]:
    return [train_score(data, A, v, TRAIN, FREE) for v in A.variants]


def test_test_period_data_never_changes_training_scores_or_choices(data: Dataset) -> None:
    """Make the test period wildly profitable, or delete it. The choice must not change."""
    original = all_scores(data)
    assert all(score.trades >= MIN_TRAIN_TRADES for score in original)
    assert len({score.expectancy_r for score in original}) == len(original)

    later = GRID > TRAIN.end
    prices = ["open", "high", "low", "close"]
    booming, missing = {}, {}
    for number, name in enumerate(("A", "B"), start=1):
        frame = table(number, 0.0002)
        boom = frame.copy()
        boom.loc[later, prices] = (
            boom.loc[later, prices].mul(np.linspace(1, 50, later.sum()), axis=0)
        )
        booming[name] = boom
        gone = frame.copy()
        gone.loc[later] = np.nan
        missing[name] = gone
    for changed in (booming, missing):
        result = all_scores(make_data(changed))
        assert result == original
        assert choose(A, result) == choose(A, original)


def test_training_data_does_change_scores() -> None:
    """Otherwise, the test above would prove nothing."""
    frame = table(1, 0.0002)
    early = GRID < TRAIN.end
    frame.loc[early, ["open", "high", "low", "close"]] *= np.linspace(1, 2, early.sum())[:, None]
    changed = make_data({"A": frame, "B": table(2, 0.0002)})
    assert all_scores(changed) != all_scores(make_data({"A": table(1, 0.0002),
                                                        "B": table(2, 0.0002)}))  # fmt: skip


def test_training_trades_that_finish_in_the_test_period_are_an_error(
    data: Dataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    from signalbot.research import walkforward

    frame = table(1)
    late = make_signals(frame, 1, 0)
    late = late[late.index >= TRAIN.end - 4 * BAR]
    # A far stop and target, so the trade stays open.
    late["stop"], late["atr"] = late["price"] * 0.8, late["price"] * 0.1
    coin = replace(
        make_data({"A": frame}).coins["A"], signals={(A.name, "ema20"): late}
    )
    monkeypatch.setattr(walkforward, "MARGIN", pd.Timedelta(0))
    with pytest.raises(RuntimeError, match="after the training period"):
        train_score(Dataset(GRID, {"A": coin}), A, A.variants[1], TRAIN, FREE)


# --- testing ----------------------------------------------------------------------------


def choice(variant: int | None, fold: Fold = FOLD) -> FoldChoice:
    return FoldChoice(fold, (), None if variant is None else A.variants[variant])


def test_each_fold_uses_only_its_chosen_rule_and_target(data: Dataset) -> None:
    middle = TEST.start + 10 * DAY
    folds = [
        Fold("1", TRAIN, Period(TEST.start, middle)),
        Fold("2", TRAIN, Period(middle, TEST.end)),
    ]
    choices = [choice(1, folds[0]), choice(4, folds[1])]  # ema20-2.5R, then vwap-1.5R
    signals = chosen_signals(data, A, choices)
    for name, found in signals.items():
        first = found[found.index < middle]
        second = found[found.index >= middle]
        raw = data.coins[name].signals
        assert first.index.isin(raw[A.name, "ema20"].index).all()
        assert second.index.isin(raw[A.name, "vwap"].index).all()
        assert (set(first["target_r"]), set(second["target_r"])) == ({2.5}, {1.5})
        assert first.index.max() < middle - MARGIN
    result = run_test(data, A, signals, folds, FREE)
    targets = {t.entry.target_r for t in result.trades if t.entry_time < middle}
    assert targets == {2.5}
    assert {t.entry.target_r for t in result.trades if t.entry_time >= middle} == {1.5}
    assert result.equity.index[0] == TEST.start
    assert result.equity.index[-1] == TEST.end
    total = sum(t.net for t in result.trades)
    assert result.equity.iloc[-1] == pytest.approx(FREE.starting_equity + total)


def test_fold_without_a_choice_has_no_trades(data: Dataset) -> None:
    signals = chosen_signals(data, A, [choice(None)])
    assert signals == {}
    result = run_test(data, A, signals, [FOLD], FREE)
    assert result.trades == ()
    assert (result.equity == FREE.starting_equity).all()


@pytest.mark.parametrize("delay", [0, 1])
def test_every_test_trade_finishes_inside_its_period(data: Dataset, delay: int) -> None:
    signals = chosen_signals(data, A, [choice(0)])
    result = run_test(data, A, signals, [FOLD], FREE, entry_delay_bars=delay)
    assert len(result.trades) > 5
    for trade in result.trades:
        assert TEST.start <= trade.entry_time
        assert data.times[trade.settled_row] <= TEST.end


def test_test_signals_need_their_own_target(data: Dataset) -> None:
    with pytest.raises(ValueError, match="target"):
        run_test(data, A, data.signals(A.name, "ema20"), [FOLD], FREE)


# --- filters ------------------------------------------------------------------------------


def context(**values: float) -> pd.DataFrame:
    defaults = {
        "direction": LONG, "funding_8h": 0.0, "funding_above": 0.5, "funding_below": 0.5,
        "oi_change_4h": 0.01, "oi_status": STATUS_CODES["ok"],
    }  # fmt: skip
    return pd.DataFrame([defaults | values], index=[START])


def kept(strategy: str, chosen: Filter, **values: float) -> bool:
    return len(apply_filter(context(**values), strategy, chosen)) == 1


@pytest.mark.parametrize(
    ("direction", "rate", "above", "below", "expected"),
    [
        (LONG, 0.001, 0.9, 0.0, False),
        (LONG, 0.001, 0.89, 0.0, True),
        (LONG, -0.001, 0.95, 0.0, True),  # extreme, but not positive
        (LONG, 0.0, 0.95, 0.0, True),
        (LONG, -0.001, 0.0, 0.95, True),  # that rule is for shorts
        (SHORT, -0.001, 0.0, 0.9, False),
        (SHORT, -0.001, 0.0, 0.89, True),
        (SHORT, 0.001, 0.0, 0.95, True),
        (SHORT, 0.001, 0.95, 0.0, True),
        (LONG, 0.001, np.nan, 0.0, True),  # missing data turns off the filter
    ],
)
def test_funding_filter(
    direction: int, rate: float, above: float, below: float, expected: bool
) -> None:
    values = {
        "direction": direction, "funding_8h": rate, "funding_above": above,
        "funding_below": below,
    }  # fmt: skip
    for chosen in (Filter.FUNDING, Filter.BOTH):
        # OI passes for B, so only funding can reject it.
        assert kept("B-1h", chosen, **values) == expected
    for chosen in (Filter.NONE, Filter.OI):
        assert kept("B-1h", chosen, **values)


@pytest.mark.parametrize("direction", [LONG, SHORT])
@pytest.mark.parametrize(
    ("strategy", "change", "expected"),
    [
        ("A-1h", -0.01, True), ("A-1h", 0.01, False), ("A-1h", 0.0, False),
        ("B-30m", 0.01, True), ("B-30m", -0.01, False), ("B-1h", 0.0, False),
        ("C-30m", -0.01, True), ("C-1h", 0.01, False),
    ],
)  # fmt: skip
def test_oi_filter(direction: int, strategy: str, change: float, expected: bool) -> None:
    values = {"direction": direction, "oi_change_4h": change}
    for chosen in (Filter.OI, Filter.BOTH):
        assert kept(strategy, chosen, **values) == expected
        # Blocked, unavailable or missing OI never stops a signal.
        for code in ("blocked", "unavailable"):
            assert kept(strategy, chosen, **values, oi_status=STATUS_CODES[code])
        assert kept(strategy, chosen, direction=direction, oi_change_4h=np.nan)
    assert kept(strategy, Filter.FUNDING, **values)


def test_one_missing_input_does_not_turn_off_the_other_filter() -> None:
    crowded = {"funding_8h": 0.001, "funding_above": 0.95, "funding_below": 0.0}
    assert not kept("A-1h", Filter.BOTH, **crowded, oi_change_4h=np.nan)
    assert not kept("A-1h", Filter.BOTH, funding_8h=np.nan, oi_change_4h=0.01)
