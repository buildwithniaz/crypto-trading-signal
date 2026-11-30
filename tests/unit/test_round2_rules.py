"""Every round 2 pass rule, at, just below and just above its limit."""

import math
from dataclasses import replace

import numpy as np
import pytest
from test_baselines import metrics

from signalbot.research.round2_rules import (
    FoldReturn,
    LeaveOneOut,
    RotationResults,
    TradeResults,
    rotation_checks,
    trade_checks,
    without_best_coin,
    without_best_days,
    without_best_group,
)

FINE = LeaveOneOut("x", 0.01)
NAN, INF = math.nan, math.inf


def trade_folds(good: int, trades: int = 3):  # noqa: ANN201
    return [metrics(trades=trades, expectancy_r=0.01)] * good + [
        metrics(trades=0, expectancy_r=None)
    ] * (12 - good)


TRADES = TradeResults(
    combined=metrics(trades=100, expectancy_r=0.1, profit_factor=1.2),
    folds=trade_folds(7),
    p=0.01,
    lower_excess=0.001,
    delayed=metrics(expectancy_r=0.001),
    double_slippage=metrics(expectancy_r=0.001),
    without_coin=FINE,
    without_fold=FINE,
    final_variant="x",
)


def failed(name: str = "H1", **changes) -> list[int]:  # noqa: ANN003
    checks = trade_checks(name, replace(TRADES, **changes))
    assert len(checks) == 11
    return [number for number, check in enumerate(checks) if not check.passed]


def test_every_trade_limit() -> None:
    assert failed() == []
    for value in (0.0, -0.1, NAN, INF):
        assert failed(combined=metrics(expectancy_r=value)) == [0]
    for value in (1.1999, NAN):
        assert failed(combined=metrics(profit_factor=value)) == [1]
    assert failed(combined=metrics(trades=99)) == [2]
    assert failed("H3", combined=metrics(trades=60)) == []
    assert failed("H3", combined=metrics(trades=59)) == [2]
    assert failed(folds=trade_folds(6)) == [3]
    assert failed(folds=trade_folds(12, trades=2)) == [3]
    assert failed(folds=[metrics(expectancy_r=0.0)] * 12) == [3]
    for value in (0.01001, 10.1 / 1001, None, NAN):
        assert failed(p=value) == [4]
    assert failed(p=10 / 1001) == []  # 9 of the 1,000 were at least as good
    for value in (0.0, -0.1, None, NAN, INF):
        assert failed(lower_excess=value) == [5]
        assert failed(delayed=metrics(expectancy_r=value)) == [6]
        assert failed(double_slippage=metrics(expectancy_r=value)) == [7]
        assert failed(without_coin=LeaveOneOut("x", value)) == [8]
        assert failed(without_fold=LeaveOneOut("x", value)) == [9]
    assert failed(final_variant=None) == [10]


def test_no_trades_fails_everything_and_no_losing_trades_is_allowed() -> None:
    empty = metrics(trades=0, expectancy_r=None, profit_factor=None)
    nothing = {
        "combined": empty, "folds": trade_folds(0), "p": None, "lower_excess": None,
        "delayed": empty, "double_slippage": empty, "without_coin": LeaveOneOut(None, None),
        "without_fold": LeaveOneOut(None, None), "final_variant": None,
    }  # fmt: skip
    assert failed(**nothing) == list(range(11))
    assert failed(combined=metrics(profit_factor=None)) == []


ROTATION = RotationResults(
    long_short=False,
    total_return=0.001,
    sharpe=1.0,
    active_days=365,
    ruined=False,
    folds=[FoldReturn(0.001, 21)] * 7 + [FoldReturn(0.0, 0)] * 5,
    p=0.01,
    p_before_costs=0.01,
    lower_alpha=0.00001,
    delayed_sharpe=0.001,
    double_slippage_return=0.001,
    without_coin=FINE,
    without_fold=FINE,
    max_drawdown=0.5,
    btc_max_drawdown=0.5,
    btc_sharpe=0.99,
    beta=1.0,
    final_variant="x",
)
NEUTRAL = replace(ROTATION, long_short=True, max_drawdown=0.3, beta=0.2, btc_sharpe=9.0)


def broken(base: RotationResults, **changes) -> list[int]:  # noqa: ANN003
    checks = rotation_checks(replace(base, **changes))
    assert len(checks) == 14
    return [number for number, check in enumerate(checks) if not check.passed]


@pytest.mark.parametrize("base", [ROTATION, NEUTRAL], ids=["H2a", "H2b"])
def test_every_shared_portfolio_limit(base: RotationResults) -> None:
    assert broken(base) == []
    for value in (0.0, -0.1, NAN):
        assert broken(base, total_return=value) == [0]
    assert broken(base, ruined=True) == [0]
    low = {"btc_sharpe": -9.0}
    for value in (0.999, NAN):
        failures = broken(base, sharpe=value, **low)
        assert failures[0] == 1 and set(failures) <= {1, 12}
    assert 1 in broken(base, sharpe=None)
    assert broken(base, active_days=364) == [2]
    assert broken(base, folds=[FoldReturn(0.1, 21)] * 6 + [FoldReturn(0.0, 90)] * 6) == [3]
    assert broken(base, folds=[FoldReturn(0.1, 20)] * 12) == [3]
    for value in (0.0101, None, NAN):
        assert broken(base, p=value) == [4]
        assert broken(base, p_before_costs=value) == [5]
    for value in (0.0, -0.1, None, NAN):
        assert broken(base, lower_alpha=value) == [6]
        assert broken(base, delayed_sharpe=value) == [7]
        assert broken(base, without_coin=LeaveOneOut("x", value)) == [9]
        assert broken(base, without_fold=LeaveOneOut("x", value)) == [10]
    for value in (0.0, -1.0, NAN):
        assert broken(base, double_slippage_return=value) == [8]
    assert broken(base, max_drawdown=NAN) == [11]
    assert broken(base, final_variant=None) == [13]


def test_each_strategys_own_portfolio_limits() -> None:
    assert broken(ROTATION, max_drawdown=0.5001) == [11]
    assert broken(ROTATION, btc_sharpe=1.0) == [12]  # it must be higher, not equal
    assert broken(ROTATION, btc_sharpe=None) == [12]
    assert broken(ROTATION, beta=None) == []  # beta isn't a rule for H2a
    assert broken(NEUTRAL, max_drawdown=0.3001) == [11]
    assert broken(NEUTRAL, btc_max_drawdown=0.01) == []
    assert broken(NEUTRAL, beta=-0.2) == []
    for value in (0.2001, -0.2001, None, NAN):
        assert broken(NEUTRAL, beta=value) == [12]


def test_both_portfolios_share_the_same_rule_names() -> None:
    names = [[c.name for c in rotation_checks(base)] for base in (ROTATION, NEUTRAL)]
    assert names[0] == names[1]
    names = [[c.name for c in trade_checks(name, TRADES)] for name in ("H1", "H3")]
    assert names[0] == names[1]


# --- without the best coin or test period ----------------------------------------------------


def test_the_best_group_has_the_highest_total_not_the_highest_average() -> None:
    groups = {"A": [5.0], "B": [2.0, 2.0, 2.0], "C": [-1.0, 0.5]}
    assert without_best_group(groups) == LeaveOneOut("B", pytest.approx(1.5))
    # Even if every group loses, the best one is left out.
    assert without_best_group({"A": [-1.0], "B": [-3.0]}) == LeaveOneOut("A", -3.0)
    assert without_best_group({"A": [5.0], "B": []}) == LeaveOneOut("A", None)
    assert without_best_group({}) == LeaveOneOut(None, None)


def test_a_portfolios_best_coin_is_removed_every_day() -> None:
    coins = {"A": np.array([0.03, 0.0, 0.01]), "B": np.array([0.01, -0.02, 0.02])}
    returns = coins["A"] + coins["B"]
    found = without_best_coin(returns, coins)
    assert found == LeaveOneOut("A", pytest.approx(0.01 / 3))
    assert without_best_coin(returns, {}) == LeaveOneOut(None, None)


def test_a_portfolios_best_test_period_is_left_out() -> None:
    returns = np.array([0.1, 0.2, 0.0, -0.1, 0.02, 0.04])
    folds = {"1": (0.32, slice(0, 2)), "2": (-0.1, slice(2, 4)), "3": (0.06, slice(4, 6))}
    assert without_best_days(returns, folds) == LeaveOneOut("1", pytest.approx(-0.01))
    only = {"1": (0.32, slice(0, 6))}
    assert without_best_days(returns, only) == LeaveOneOut("1", None)
    assert without_best_days(returns, {}) == LeaveOneOut(None, None)
