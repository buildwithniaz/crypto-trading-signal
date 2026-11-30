"""Random entries match the strategy, and buy-and-hold pays every cost."""

from collections import Counter
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from test_backtest import COSTLY, FREE
from test_walkforward import (
    BAR,
    DAY,
    FOLD,
    GRID,
    START,
    TEST,
    A,
    choice,
    make_data,
    table,
)

from signalbot.backtest.market import build_market
from signalbot.marketdata.funding import FundingHistory, empty_funding
from signalbot.regime.classifier import Regime
from signalbot.research import baselines
from signalbot.research.baselines import RandomResult, random_entries
from signalbot.research.buyhold import HoldResult, buy_and_hold
from signalbot.research.dataset import Dataset
from signalbot.research.metrics import Metrics
from signalbot.research.promotion import development_checks
from signalbot.research.walkforward import MARGIN, chosen_signals, run_test

TARGETS = {FOLD.name: 1.5}


@pytest.fixture(scope="module")
def data() -> Dataset:
    return make_data({"A": table(1, 0.0002), "B": table(2, 0.0002)})


@pytest.fixture(scope="module")
def trades(data: Dataset):  # noqa: ANN201
    signals = chosen_signals(data, A, [choice(0)])
    found = run_test(data, A, signals, [FOLD], FREE).trades
    assert len(found) >= 10
    return found


def simulate(data: Dataset, trades, runs: int = 5, **options) -> RandomResult:  # noqa: ANN001
    return random_entries(
        data, A, trades, [1.0, 1.5], TARGETS, [FOLD], FREE, runs=runs, **options
    )


def captured(data: Dataset, trades, monkeypatch: pytest.MonkeyPatch, runs: int = 5) -> list:  # noqa: ANN001
    """The final backtest from each simulation."""
    results, real = [], baselines.run_backtest

    def spy(*arguments):  # noqa: ANN002, ANN202
        result = real(*arguments)
        results.append(result)
        return result

    monkeypatch.setattr(baselines, "run_backtest", spy)
    simulate(data, trades, runs)
    return results


def test_random_runs_are_repeatable_but_different_from_each_other(
    data: Dataset, trades
) -> None:  # noqa: ANN001
    first = simulate(data, trades)
    assert first == simulate(data, trades)
    assert len(set(first.expectancies)) == 5
    assert simulate(data, trades, seed=1) != first
    # Adding more runs doesn't change the earlier ones.
    assert simulate(data, trades, runs=7).expectancies[:5] == first.expectancies


def test_random_trades_match_coin_direction_regime_and_count(
    data: Dataset, trades, monkeypatch: pytest.MonkeyPatch  # noqa: ANN001
) -> None:
    def cells(found) -> Counter:  # noqa: ANN001
        return Counter(
            (t.entry.symbol, t.entry.direction, t.entry.context["regime"]) for t in found
        )

    # About as busy as real coins. The full set is too crowded to match.
    few = trades[::6]
    wanted = cells(few)
    results = captured(data, few, monkeypatch)
    matched = [r for r in results if cells(r.trades) == wanted]
    assert len(matched) >= 4
    for result in matched:
        assert {t.entry.target_r for t in result.trades} == {1.5}
        distances = {
            round(abs(data.coins[t.entry.symbol].market.close[t.entry.row] - t.entry.stop)
                  / data.coins[t.entry.symbol].atr["1h"][t.entry.row], 6)
            for t in result.trades
        }  # fmt: skip
        assert distances <= {1.0, 1.5}


def test_random_entries_only_at_allowed_times(
    trades, monkeypatch: pytest.MonkeyPatch  # noqa: ANN001
) -> None:
    base = make_data({"A": table(1, 0.0002), "B": table(2, 0.0002)})
    half = np.asarray(GRID >= TEST.start + 8 * DAY)
    quarter = np.asarray(GRID < TEST.start + 14 * DAY)
    regime = np.where(quarter, int(Regime.TREND_UP), int(Regime.RANGE))
    blocked = np.asarray(GRID.hour == 12)
    limited = Dataset(
        GRID,
        {
            name: replace(coin, eligible=half, regime=regime, longs_blocked=blocked)
            for name, coin in base.coins.items()
        },
    )
    results = captured(limited, trades, monkeypatch)
    times = [t.entry_time for r in results for t in r.trades]
    assert len(times) > 20
    for time in times:
        assert TEST.start + 8 * DAY <= time < TEST.start + 14 * DAY
        assert time.hour != 12
        assert time < TEST.end - MARGIN


def test_unmatched_simulations_are_reported(trades) -> None:  # noqa: ANN001
    base = make_data({"A": table(1), "B": table(2)})
    only = np.asarray(GRID == TEST.start + 2 * DAY)  # one possible entry time per coin
    limited = Dataset(GRID, {n: replace(c, eligible=only) for n, c in base.coins.items()})
    result = simulate(limited, trades, runs=3)
    assert result.wanted_trades == len(trades)
    assert result.unmatched == 3
    assert max(result.trade_counts) <= 2


def test_a_large_edge_beats_random_and_no_edge_does_not(data: Dataset) -> None:
    result = RandomResult(tuple(np.linspace(-1, 1, 1001)), 5, (5,) * 1001)
    assert result.threshold == pytest.approx(0.9)
    assert result.unmatched == 0


def test_random_entries_need_trades(data: Dataset) -> None:
    with pytest.raises(ValueError, match="no trades"):
        simulate(data, ())


# --- buy and hold ---------------------------------------------------------------------

FIRST = date(2024, 1, 1)
SECOND = date(2024, 2, 1)
END = START + 50 * DAY


def flat(price: float = 100.0, later: float | None = None) -> pd.DataFrame:
    """A constant price that can change once, after the first bar of January."""
    frame = pd.DataFrame(price, index=GRID, columns=["open", "high", "low", "close"])
    if later is not None:
        frame.iloc[100:] = later
    frame["volume"] = 1e6
    frame["true_range"] = 0.0
    frame["atr14"] = 0.0
    return frame


def market(name: str, frame: pd.DataFrame, rates: dict[int, float] | None = None):  # noqa: ANN201
    funding = empty_funding()
    if rates:
        index = pd.DatetimeIndex([GRID[row] for row in rates])
        funding = FundingHistory(pd.Series(list(rates.values()), index=index))
    return build_market(name, frame, funding, GRID)


# Volume history needs 12 hours, so start after the first day.
BEGIN = date(2024, 1, 1)


def hold(markets: dict, lists: dict, config=FREE):  # noqa: ANN001, ANN201
    return buy_and_hold(markets, lists, config, START, END)


def test_holding_one_coin_follows_its_price_without_leverage() -> None:
    result = hold({"A": market("A", flat(later=200.0))}, {FIRST: ["A"]})
    # 99.5% is invested. The rest is kept for costs.
    assert result.total_return == pytest.approx(0.995)
    assert result.equity.index[0] == START
    assert result.equity.index[-1] == END
    assert result.equity.iloc[0] == FREE.starting_equity
    falling = hold({"A": market("A", flat(later=50.0))}, {FIRST: ["A"]})
    assert falling.max_drawdown == pytest.approx(0.4975)


def test_equal_amounts_and_monthly_rebalancing() -> None:
    markets = {
        "A": market("A", flat(later=200.0)),
        "B": market("B", flat()),
        "C": market("C", flat()),
    }
    both = hold(markets, {FIRST: ["A", "B"]})
    assert both.total_return == pytest.approx(0.995 / 2)
    # A's gains happen before February, so replacing it keeps them.
    changed = hold(markets, {FIRST: ["A", "B"], SECOND: ["B", "C"]})
    assert changed.total_return == pytest.approx(0.995 / 2, rel=1e-3)
    # A later month never affects earlier equity.
    before = both.equity[both.equity.index < pd.Timestamp(SECOND, tz="UTC")]
    assert changed.equity.loc[before.index].equals(before)


def test_fees_slippage_and_funding_are_paid() -> None:
    fees = FREE.model_copy(update={"taker_fee": 0.001, "slippage_base": 0.002})
    result = hold({"A": market("A", flat())}, {FIRST: ["A"]}, fees)
    # About 0.3% to buy and again to sell.
    assert result.total_return == pytest.approx(-0.006, rel=0.02)
    assert result.costs == pytest.approx(-result.total_return * FREE.starting_equity)

    charged = hold({"A": market("A", flat(), {200: 0.01, 300: -0.004})}, {FIRST: ["A"]})
    assert charged.funding == pytest.approx(-0.006 * 9950)
    assert charged.equity.iloc[-1] == pytest.approx(10_000 + charged.funding)
    # The settlement at the first row is before anything is held.
    assert hold({"A": market("A", flat(), {0: 0.5})}, {FIRST: ["A"]}).funding == 0


def test_stopped_coins_cannot_be_bought_and_are_sold_at_the_last_price() -> None:
    stopped = flat()
    february = GRID.get_loc(pd.Timestamp(SECOND, tz="UTC"))
    stopped.iloc[february - 50 :, stopped.columns.get_loc("volume")] = 0.0
    markets = {"A": market("A", stopped), "B": market("B", flat())}
    costs = FREE.model_copy(update={"slippage_base": 0.01})
    cannot_buy = hold(markets, {FIRST: ["B"], SECOND: ["A"]})
    assert cannot_buy.total_return == pytest.approx(0, abs=1e-9)

    sold = hold(markets, {FIRST: ["A"], SECOND: ["B"]}, costs)
    normal = hold(
        {"A": market("A", flat()), "B": market("B", flat())},
        {FIRST: ["A"], SECOND: ["B"]},
        costs,
    )
    # Selling A costs 3% instead of 1%.
    assert normal.total_return - sold.total_return == pytest.approx(0.02, rel=0.05)


def test_coin_that_starts_late_with_earlier_funding_does_not_break_the_result() -> None:
    """Zero coins x a missing price used to make the whole result NaN."""
    late = flat()
    february = GRID.get_loc(pd.Timestamp(SECOND, tz="UTC"))
    late.iloc[: february + 20] = np.nan
    rates = {200: 0.01, 2000: 0.01, february + 100: 0.002}
    markets = {"A": market("A", flat()), "B": market("B", late, rates)}
    # B is never held, so its funding never counts.
    result = hold(markets, {FIRST: ["A"]})
    assert (result.funding, result.costs) == (0, 0)
    assert np.isfinite(result.equity).all()
    # B is listed, but it can't be bought because it isn't trading yet.
    result = hold(markets, {FIRST: ["A"], SECOND: ["B"]})
    assert (result.funding, result.equity.iloc[-1]) == (0, pytest.approx(10_000))
    # If it starts before February, it's bought and its later funding is paid.
    late = flat()
    late.iloc[: february - 100] = np.nan
    markets["B"] = market("B", late, rates)
    result = hold(markets, {FIRST: ["A"], SECOND: ["B"]})
    assert result.funding == pytest.approx(-0.002 * 9_950, rel=0.01)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
@pytest.mark.parametrize("field", ["equity", "costs", "funding"])
def test_buy_and_hold_refuses_values_that_are_not_finite(field: str, bad: float) -> None:
    values = {"equity": pd.Series([1.0, 2.0]), "costs": 0.0, "funding": 0.0}
    assert HoldResult(**values).total_return == 1
    values[field] = pd.Series([1.0, bad]) if field == "equity" else bad
    with pytest.raises(ValueError, match="finite"):
        HoldResult(**values)


def test_it_never_borrows_even_with_high_costs() -> None:
    from signalbot.research.buyhold import _Account

    markets = {name: market(name, flat()) for name in "ABCD"}
    account = _Account(markets, COSTLY.model_copy(update={"slippage_base": 0.02}))
    account.rebalance(list("ABCD"), 200)
    assert account.cash >= -0.03 * COSTLY.starting_equity / 4
    assert sum(q * 100 for q in account.held.values()) <= COSTLY.starting_equity


def test_the_first_month_needs_a_list() -> None:
    with pytest.raises(ValueError, match="first month"):
        hold({"A": market("A", flat())}, {SECOND: ["A"]})
    with pytest.raises(ValueError, match="time grid"):
        buy_and_hold({"A": market("A", flat())}, {BEGIN: ["A"]}, FREE, START, START - BAR)


# --- promotion -------------------------------------------------------------------------


def metrics(**values) -> Metrics:  # noqa: ANN003
    defaults = {
        "trades": 100, "trades_per_week": 1.0, "win_rate": 0.5, "average_gross_r": 0.3,
        "expectancy_r": 0.1, "expectancy_percent": 0.05, "profit_factor": 1.2,
        "max_drawdown": 0.1, "longest_losing_streak": 3, "exposure": 0.5, "slippage_r": 0.1,
        "fees_r": 0.1, "funding_r": 0.0, "interval": (0.0, 0.2),
    }  # fmt: skip
    return Metrics(**(defaults | values))


def failed(
    combined: Metrics | None = None, positive: int = 7, threshold: float | None = 0.09,
    delayed: float | None = 0.01, final: str | None = "x",
) -> list[int]:  # fmt: skip
    folds = [metrics(expectancy_r=0.1)] * positive + [metrics(expectancy_r=None)] * (12 - positive)
    checks = development_checks(
        combined or metrics(), folds, threshold, metrics(expectancy_r=delayed), final
    )
    return [number for number, check in enumerate(checks) if not check.passed]


def test_every_promotion_limit() -> None:
    assert failed() == []
    assert failed(metrics(expectancy_r=0.0), threshold=-1) == [0]
    assert failed(metrics(profit_factor=1.19)) == [1]
    assert failed(metrics(trades=99)) == [2]
    assert failed(positive=6) == [3]
    assert failed(threshold=0.1) == [4]  # equal doesn't beat it
    assert failed(threshold=None) == [4]
    assert failed(delayed=0.0) == [5]
    assert failed(delayed=None) == [5]
    assert failed(final=None) == [6]


def test_no_trades_fails_and_no_losing_trades_is_allowed() -> None:
    empty = metrics(trades=0, expectancy_r=None, profit_factor=None)
    assert failed(empty, positive=0, threshold=None, delayed=None, final=None) == list(range(7))
    assert failed(metrics(profit_factor=None)) == []
