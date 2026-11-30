"""The approved promotion rules, except the holdout, which is a separate later step.

Passing here only means a strategy can be considered for the holdout. It isn't
approved for paper trading.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from signalbot.research.metrics import Metrics

MIN_TRADES = 100
MIN_PROFIT_FACTOR = 1.2


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


def development_checks(
    combined: Metrics,
    folds: Sequence[Metrics],
    random_threshold: float | None,
    delayed: Metrics,
    final_variant: str | None,
) -> list[Check]:
    """Every check must pass. A value that can't be calculated never passes.

    The one exception is the profit factor. If no trades lose, it's undefined,
    and any gains pass.
    """
    expectancy = combined.expectancy_r
    factor = combined.profit_factor
    no_losses = factor is None and combined.trades > 0
    factor_passes = no_losses and (expectancy or 0) > 0
    if factor is not None:
        factor_passes = factor >= MIN_PROFIT_FACTOR
    positive = sum((fold.expectancy_r or 0) > 0 for fold in folds)
    needed = len(folds) // 2 + 1
    beats_random = (
        expectancy is not None
        and random_threshold is not None
        and expectancy > random_threshold
    )
    return [
        Check("Expectancy above 0 after all costs", _above_zero(expectancy), _r(expectancy)),
        Check(
            f"Profit factor of at least {MIN_PROFIT_FACTOR}",
            factor_passes,
            "undefined, no losing trades" if no_losses else _plain(factor),
        ),
        Check(
            f"At least {MIN_TRADES} trades", combined.trades >= MIN_TRADES, str(combined.trades)
        ),
        Check(
            f"Positive in at least {needed} of {len(folds)} folds",
            positive >= needed,
            f"{positive} of {len(folds)}",
        ),
        Check(
            "Beats the 95th percentile of random entries",
            beats_random,
            f"{_r(expectancy)} compared with {_r(random_threshold)}",
        ),
        Check(
            "Expectancy above 0 with entry 15 minutes later",
            _above_zero(delayed.expectancy_r),
            _r(delayed.expectancy_r),
        ),
        Check(
            "A final variant qualifies using the last 6 months before the holdout",
            final_variant is not None,
            final_variant or "none",
        ),
    ]


def _above_zero(value: float | None) -> bool:
    return value is not None and value > 0


def _r(value: float | None) -> str:
    return "none" if value is None else f"{value:+.3f}R"


def _plain(value: float | None) -> str:
    return "none" if value is None else f"{value:.2f}"
