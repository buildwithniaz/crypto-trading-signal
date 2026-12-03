"""Random entries for H1 and H3 that always match the strategy's trade count.

Each real trade gets its own random trades. They aren't in a shared portfolio,
so one can't stop another. Every one already passed the same entry rules.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signalbot.backtest.engine import RunOptions, try_entry
from signalbot.backtest.trade import Trade
from signalbot.config import BacktestConfig
from signalbot.research.dataset import CoinResearch, Dataset
from signalbot.research.metrics import Period
from signalbot.research.resampling import lower_average, p_value
from signalbot.research.walkforward import Fold
from signalbot.setups.base import LONG, SHORT, Strategy
from signalbot.setups.slow import SlowVariant, slow_columns

RANDOM_RUNS = 1000
MIN_TIMES = 30
DAY = pd.Timedelta(days=1)


@dataclass(frozen=True)
class MatchedResult:
    """None for both tests means a trade didn't have enough possible times."""

    expectancies: tuple[float, ...]  # one for each simulation
    trades: int  # the same in every simulation
    p: float | None
    lower_excess: float | None  # 5th percentile of R above the matched average
    any_regime: int  # trades that needed the wider regime search
    unmatched: int  # trades that still had too few times
    fewest_times: int  # the smallest number of possible times for any trade
    highest_slippage: float


def matched_entries(
    data: Dataset,
    strategy: Strategy,
    trades: Sequence[Trade],
    choices: Mapping[str, SlowVariant],
    allowed: Mapping[int, Mapping[str, np.ndarray]],
    folds: Sequence[Fold],
    last_entry: pd.Timestamp,
    config: BacktestConfig,
    runs: int = RANDOM_RUNS,
    seed: int = 0,
) -> MatchedResult:
    """`choices` has each traded fold's variant. `allowed` has each universe's rows.

    Entries must be before `last_entry`, as for the strategy.
    """
    if not trades:
        raise ValueError("there are no trades to compare with")
    period = Period(folds[0].test.start, folds[-1].test.end)
    days = (period.end - period.start) // DAY
    totals, counts = np.zeros(days), np.zeros(days)
    sums = np.zeros(runs)
    wider = unmatched = 0
    fewest, highest = len(data.times), 0.0
    for number, trade in enumerate(trades):
        fold = fold_of(trade, folds)
        variant = choices[fold.name]
        coin = data.coins[trade.entry.symbol]
        eligible = allowed[variant.top][trade.entry.symbol]
        found = _possible(
            data, coin, strategy, trade, fold, variant, eligible, last_entry, config, False
        )
        if len(found) < MIN_TIMES:
            wider += 1
            found = _possible(
                data, coin, strategy, trade, fold, variant, eligible, last_entry, config, True
            )
        # The same rules, size and exits must give exactly the same trade.
        own = found.get(trade.entry.row)
        if own is None or own.r != trade.r:
            raise RuntimeError("a real trade doesn't match its own random entry")
        fewest = min(fewest, len(found))
        if len(found) < MIN_TIMES:
            unmatched += 1
            continue
        possible = [found[row] for row in sorted(found)]
        highest = max([highest, *(item.highest_slippage for item in possible)])
        values = np.array([item.r for item in possible])
        drawn = np.random.default_rng([seed, number]).choice(values, size=runs)
        sums += drawn
        day = (trade.entry.signal_time - period.start) // DAY
        totals[day] += trade.r - drawn.mean()
        counts[day] += 1
    if unmatched:
        return MatchedResult((), len(trades), None, None, wider, unmatched, fewest, highest)
    expectancies = sums / len(trades)
    real = sum(trade.r for trade in trades) / len(trades)
    return MatchedResult(
        tuple(float(value) for value in expectancies),
        len(trades),
        p_value(real, expectancies),
        lower_average(totals, counts),
        wider,
        unmatched,
        fewest,
        highest,
    )


def fold_of(trade: Trade, folds: Sequence[Fold]) -> Fold:
    """By the signal's time, so a delayed entry can't change its fold."""
    time = trade.entry.signal_time
    return next(fold for fold in folds if fold.test.start <= time < fold.test.end)


def _possible(
    data: Dataset,
    coin: CoinResearch,
    strategy: Strategy,
    trade: Trade,
    fold: Fold,
    variant: SlowVariant,
    eligible: np.ndarray,
    last_entry: pd.Timestamp,
    config: BacktestConfig,
    any_regime: bool,
) -> dict[int, Trade]:
    """The trade at every possible time, by its row."""
    direction = trade.entry.direction
    if direction not in (LONG, SHORT):
        raise ValueError("a trade must be long or short")
    regimes = {int(trade.entry.context["regime"])}
    if any_regime:
        regimes = {
            int(r)
            for r in (strategy.long_regimes if direction == LONG else strategy.short_regimes)
        }
    first = int(data.times.searchsorted(fold.test.start))
    last = int(data.times.searchsorted(min(fold.test.end, last_entry)))
    rows = np.arange(first, last)
    times = data.times[first:last]
    atr = coin.atr[strategy.timeframe]
    closes = np.asarray((times.hour % 4 == 0) & (times.minute == 0))
    keep = (
        closes
        & eligible[rows]
        & np.isin(coin.regime[rows], sorted(regimes))
        & (atr[rows] > 0)
        # A missing close isn't a signal, even if the older close is still known.
        & np.isfinite(coin.market.close[rows])
    )
    if direction == LONG:
        keep &= ~coin.longs_blocked[rows]
    options = RunOptions(
        target_r=variant.target_r,
        time_stop=variant.hold,
        entry_start=fold.test.start,
        entry_end=last_entry,
        portfolio=False,
        curve=False,
    )
    columns = slow_columns(variant)
    found = {}
    for row in rows[keep]:
        price, size = float(coin.market.close[row]), float(atr[row])
        signal = {
            "direction": float(direction),
            "price": price,
            "stop": direction * (direction * price - variant.stop_atr * size),
            "atr": size,
            "regime": float(coin.regime[row]),
            **columns,
        }
        result = try_entry(
            config, options, coin.market, data.times[row], signal, int(row),
            trade.entry.equity, [],
        )  # fmt: skip
        if isinstance(result, Trade):
            found[int(row)] = result
    return found
