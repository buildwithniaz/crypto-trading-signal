"""Round 2's pass rules, as approved in docs/phase-2-round-2-plan.md.

Every check must pass, and a value that can't be calculated never passes.
Passing doesn't approve a strategy for anything. Both the holdout and paper
trading need the user's approval.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from signalbot.research.metrics import Metrics
from signalbot.research.promotion import MIN_PROFIT_FACTOR, Check

MIN_TRADES = {"H1": 100, "H3": 60}
MIN_FOLD_TRADES = 3
MAX_P = 0.01

MIN_SHARPE = 1.0
MIN_ACTIVE_DAYS = 365
MIN_FOLD_DAYS = 21
MAX_MARKET_NEUTRAL_DRAWDOWN = 0.30
MAX_BETA = 0.2


@dataclass(frozen=True)
class LeaveOneOut:
    """The average without the best coin or test period. None if nothing is left."""

    best: str | None
    average: float | None


@dataclass(frozen=True)
class TradeResults:
    combined: Metrics
    folds: Sequence[Metrics]  # every fold, including those without trades
    p: float | None
    lower_excess: float | None
    delayed: Metrics
    double_slippage: Metrics
    without_coin: LeaveOneOut
    without_fold: LeaveOneOut
    final_variant: str | None


@dataclass(frozen=True)
class FoldReturn:
    total_return: float
    active_days: int


@dataclass(frozen=True)
class RotationResults:
    long_short: bool
    total_return: float
    sharpe: float | None
    active_days: int
    ruined: bool
    folds: Sequence[FoldReturn]
    p: float | None
    p_before_costs: float | None
    lower_alpha: float | None
    delayed_sharpe: float | None
    double_slippage_return: float
    without_coin: LeaveOneOut
    without_fold: LeaveOneOut
    max_drawdown: float
    btc_max_drawdown: float
    btc_sharpe: float | None
    beta: float | None
    final_variant: str | None


def trade_checks(name: str, found: TradeResults) -> list[Check]:
    """H1 and H3."""
    combined = found.combined
    expectancy, factor = combined.expectancy_r, combined.profit_factor
    # If no trades lose, the profit factor is undefined, and any gains pass.
    no_losses = factor is None and combined.trades > 0
    factor_passes = _above_zero(expectancy) if no_losses else _at_least(factor, MIN_PROFIT_FACTOR)
    positive = sum(
        fold.trades >= MIN_FOLD_TRADES and _above_zero(fold.expectancy_r)
        for fold in found.folds
    )
    minimum = MIN_TRADES[name]
    return [
        Check("Expectancy above 0 after all costs", _above_zero(expectancy), _r(expectancy)),
        Check(
            f"Profit factor of at least {MIN_PROFIT_FACTOR}",
            factor_passes,
            "undefined, no losing trades" if no_losses else _plain(factor),
        ),
        Check(
            "Enough trades (H1: 100, H3: 60)", combined.trades >= minimum, str(combined.trades)
        ),
        _folds_check(positive, len(found.folds), f"{MIN_FOLD_TRADES} trades"),
        _p_check("Random entries: p at most 0.01", found.p),
        _positive_check(
            "Better than its matched random trades: 5th bootstrap percentile above 0",
            found.lower_excess, _r,
        ),
        _positive_check(
            "Expectancy above 0 with entry 15 minutes later", found.delayed.expectancy_r, _r
        ),
        _positive_check(
            "Expectancy above 0 with 2x slippage", found.double_slippage.expectancy_r, _r
        ),
        _without("coin", found.without_coin, _r),
        _without("test period", found.without_fold, _r),
        _final_check(found.final_variant),
    ]  # fmt: skip


def rotation_checks(found: RotationResults) -> list[Check]:
    """H2a and H2b."""
    positive = sum(
        fold.active_days >= MIN_FOLD_DAYS and _above_zero(fold.total_return)
        for fold in found.folds
    )
    if found.long_short:
        limit = MAX_MARKET_NEUTRAL_DRAWDOWN
        extra = Check(
            "Extra test: H2a's Sharpe ratio is above BTC's, and H2b's beta is from -0.2 to +0.2",
            found.beta is not None and abs(found.beta) <= MAX_BETA,
            "none" if found.beta is None else f"beta {found.beta:+.2f}",
        )
    else:
        limit = found.btc_max_drawdown
        higher = (
            found.sharpe is not None
            and found.btc_sharpe is not None
            and found.sharpe > found.btc_sharpe
        )
        extra = Check(
            "Extra test: H2a's Sharpe ratio is above BTC's, and H2b's beta is from -0.2 to +0.2",
            higher,
            f"{_plain(found.sharpe)} compared with {_plain(found.btc_sharpe)}",
        )
    return [
        Check(
            "Total return above 0 after all costs",
            _above_zero(found.total_return) and not found.ruined,
            "lost everything" if found.ruined else _percent(found.total_return),
        ),
        Check(
            f"Sharpe ratio of at least {MIN_SHARPE:.1f}",
            _at_least(found.sharpe, MIN_SHARPE),
            _plain(found.sharpe),
        ),
        Check(
            f"At least {MIN_ACTIVE_DAYS} days with positions",
            found.active_days >= MIN_ACTIVE_DAYS,
            str(found.active_days),
        ),
        _folds_check(positive, len(found.folds), f"{MIN_FOLD_DAYS} days with positions"),
        _p_check("Random coins, after all costs: p at most 0.01", found.p),
        _p_check(
            "Random coins, before fees and slippage: p at most 0.01", found.p_before_costs
        ),
        _positive_check(
            "Daily return not explained by BTC: 5th bootstrap percentile above 0",
            found.lower_alpha, _percent,
        ),
        _positive_check(
            "Sharpe ratio above 0 with orders 15 minutes later", found.delayed_sharpe, _plain
        ),
        _positive_check(
            "Total return above 0 with 2x slippage", found.double_slippage_return, _percent
        ),
        _without("coin", found.without_coin, _percent),
        _without("test period", found.without_fold, _percent),
        Check(
            "Max drawdown: H2a no worse than BTC's, and H2b at most 30%",
            math.isfinite(found.max_drawdown) and found.max_drawdown <= limit,
            f"{100 * found.max_drawdown:.1f}%, limit {100 * limit:.1f}%",
        ),
        extra,
        _final_check(found.final_variant),
    ]  # fmt: skip


# --- without the best coin or test period ---------------------------------------------------


def without_best_group(groups: Mapping[str, Sequence[float]]) -> LeaveOneOut:
    """For trades: leave out the group with the highest total R, then average the rest."""
    with_trades = {name: values for name, values in groups.items() if len(values)}
    if not with_trades:
        return LeaveOneOut(None, None)
    best = max(sorted(with_trades), key=lambda name: sum(with_trades[name]))
    rest = [value for name, values in with_trades.items() if name != best for value in values]
    return LeaveOneOut(best, sum(rest) / len(rest) if rest else None)


def without_best_coin(returns: np.ndarray, coins: Mapping[str, np.ndarray]) -> LeaveOneOut:
    """For portfolios: remove the best coin's daily profit. Other trades don't change."""
    if not coins:
        return LeaveOneOut(None, None)
    best = max(sorted(coins), key=lambda name: float(coins[name].sum()))
    return LeaveOneOut(best, float((returns - coins[best]).mean()))


def without_best_days(
    returns: np.ndarray, folds: Mapping[str, tuple[float, slice]]
) -> LeaveOneOut:
    """For portfolios: leave out the days of the fold with the highest return."""
    if not folds:
        return LeaveOneOut(None, None)
    best = max(folds, key=lambda name: folds[name][0])
    keep = np.ones(len(returns), dtype=bool)
    keep[folds[best][1]] = False
    return LeaveOneOut(best, float(returns[keep].mean()) if keep.any() else None)


# --- helpers ----------------------------------------------------------------------------------


def _folds_check(positive: int, folds: int, needed: str) -> Check:
    minimum = folds // 2 + 1
    return Check(
        f"Positive in at least {minimum} of {folds} folds, each with at least {needed}",
        positive >= minimum,
        f"{positive} of {folds}",
    )


def _p_check(name: str, value: float | None) -> Check:
    passed = value is not None and 0 <= value <= MAX_P
    return Check(name, passed, "none" if value is None else f"p = {value:.4f}")


def _positive_check(
    name: str, value: float | None, text: Callable[[float | None], str]
) -> Check:
    return Check(name, _above_zero(value), text(value))


def _without(what: str, found: LeaveOneOut, text: Callable[[float | None], str]) -> Check:
    return Check(
        f"Average above 0 without its best {what}",
        _above_zero(found.average),
        f"{text(found.average)} without {found.best}" if found.best else "none",
    )


def _final_check(variant: str | None) -> Check:
    return Check(
        "A final variant qualifies using the last 6 months before the holdout",
        variant is not None,
        variant or "none",
    )


def _above_zero(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > 0


def _at_least(value: float | None, minimum: float) -> bool:
    return value is not None and math.isfinite(value) and value >= minimum


def _r(value: float | None) -> str:
    return "none" if value is None else f"{value:+.3f}R"


def _plain(value: float | None) -> str:
    return "none" if value is None else f"{value:.2f}"


def _percent(value: float | None) -> str:
    return "none" if value is None else f"{100 * value:+.3f}%"
