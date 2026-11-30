"""Slippage and fees."""

import math

from signalbot.backtest.market import CoinMarket
from signalbot.config import BacktestConfig

# Keeps a sale's price above zero, even in extreme conditions.
MAX_SLIPPAGE = 0.5


def slippage(config: BacktestConfig, atr: float, volume: float, order_value: float) -> float:
    """As a share of price. Higher when volatile, and for larger orders or less volume."""
    if not (volume > 0 and math.isfinite(atr)):
        return MAX_SLIPPAGE
    impact = config.slippage_impact * atr * math.sqrt(order_value / volume)
    total = config.slippage_base + config.slippage_atr_share * atr + impact
    return min(total, MAX_SLIPPAGE)


def expected_slippage(
    config: BacktestConfig, market: CoinMarket, row: int, order_value: float
) -> float:
    """For decisions: uses only what's known at this row, without the stress multiplier."""
    return slippage(
        config, float(market.past_atr[row]), float(market.past_volume[row]), order_value
    )


def fill_slippage(
    config: BacktestConfig, market: CoinMarket, bar: int, order_value: float
) -> float:
    """For simulated fills: the worse of earlier conditions and the fill bar's own.

    If conditions just before the fill are unknown, for example after a missing
    candle, this uses their latest known values. Conditions that have never been
    known still give `MAX_SLIPPAGE`.
    """
    if bar < 1:
        # Row -1 would be the last row, which is in the future.
        raise ValueError("a fill needs an earlier row")
    earlier = bar - 1
    atr = _worse(max, float(market.fill_atr[earlier]), float(market.bar_range[bar]))
    volume = _worse(min, float(market.fill_volume[earlier]), float(market.dollar_volume[bar]))
    base = slippage(config, atr, volume, order_value)
    return min(base * config.slippage_multiplier, MAX_SLIPPAGE)


def _worse(choose, first: float, second: float) -> float:  # noqa: ANN001
    """Use whichever value is known if the other is missing."""
    known = [value for value in (first, second) if math.isfinite(value)]
    return choose(known) if known else math.nan
