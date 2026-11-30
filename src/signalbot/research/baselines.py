"""Random entries, with the same exits, costs and limits as the strategies."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signalbot.backtest.engine import RunOptions, run_backtest
from signalbot.backtest.trade import Trade
from signalbot.config import BacktestConfig
from signalbot.research.dataset import Dataset
from signalbot.research.walkforward import MARGIN, Fold
from signalbot.setups.base import LONG, SIGNAL_COLUMNS, Strategy

RANDOM_RUNS = 1000
# Some random entries are skipped by the cost or portfolio rules. Try this many
# times to replace them, then report any that are still short.
MAX_ROUNDS = 6
PERCENTILE = 95

# Random trades match the number of real trades in each of these groups.
Cell = tuple[str, str, int, int]  # coin, fold, direction, regime


@dataclass(frozen=True)
class RandomResult:
    expectancies: tuple[float, ...]
    wanted_trades: int
    trade_counts: tuple[int, ...]
    # The worst single fill in the final simulations, as a share of price.
    highest_slippage: float = 0.0

    @property
    def threshold(self) -> float:
        """The 95th percentile. A strategy must be above this."""
        return float(np.percentile(self.expectancies, PERCENTILE))

    @property
    def unmatched(self) -> int:
        """How many simulations didn't match the number of trades exactly."""
        return sum(count != self.wanted_trades for count in self.trade_counts)


def _cell(trade: Trade, folds: Sequence[Fold]) -> Cell:
    # Use the signal's time, because a delayed entry can be in another month.
    fold = next(f for f in folds if f.test.start <= trade.entry.signal_time < f.test.end)
    entry = trade.entry
    return entry.symbol, fold.name, entry.direction, int(entry.context["regime"])


def random_entries(
    data: Dataset,
    strategy: Strategy,
    trades: Sequence[Trade],
    stop_distances: Sequence[float],
    targets: Mapping[str, float],
    folds: Sequence[Fold],
    config: BacktestConfig,
    runs: int = RANDOM_RUNS,
    seed: int = 0,
) -> RandomResult:
    """Random entry times that match the strategy's trades.

    Each run has the same number of trades for each coin, fold, direction and
    regime. Each stop distance (in ATR) is drawn from `stop_distances`, and each
    fold uses its chosen target. Exits, costs and portfolio limits are the same.
    """
    if not trades or not stop_distances:
        raise ValueError("there are no trades to compare with")
    wanted = Counter(_cell(trade, folds) for trade in trades)
    by_name = {fold.name: fold for fold in folds}
    pools = {cell: _pool(data, strategy, cell, by_name[cell[1]]) for cell in wanted}
    options = RunOptions(
        target_r=strategy.variants[0].target_r,
        time_stop=strategy.time_stop,
        entry_start=folds[0].test.start,
        entry_end=folds[-1].test.end,
        curve=False,
    )
    distances = np.asarray(stop_distances, dtype=float)
    expectancies, counts = [], []
    highest = 0.0
    for number in range(runs):
        random = np.random.default_rng([seed, number])
        # A random order. Each time is used at most once per simulation.
        order = {cell: random.permutation(pool) for cell, pool in pools.items()}
        used = dict.fromkeys(wanted, 0)
        drawn: list[tuple[Cell, int, float]] = []
        missing = wanted
        result = None
        for _ in range(MAX_ROUNDS):
            for cell in sorted(missing):
                rows = order[cell][used[cell] : used[cell] + missing[cell]]
                used[cell] += len(rows)
                for row in rows:
                    drawn.append((cell, int(row), float(random.choice(distances))))
            result = run_backtest(
                _signals(data, strategy, drawn, targets), data.markets, config, options
            )
            found = Counter(_cell(trade, folds) for trade in result.trades)
            missing = wanted - found  # only positive differences
            if not missing or all(used[cell] >= len(order[cell]) for cell in missing):
                break
        values = [trade.r for trade in result.trades]
        expectancies.append(sum(values) / len(values) if values else 0.0)
        counts.append(len(values))
        highest = max([highest, *(trade.highest_slippage for trade in result.trades)])
    return RandomResult(tuple(expectancies), sum(wanted.values()), tuple(counts), highest)


def _pool(data: Dataset, strategy: Strategy, cell: Cell, fold: Fold) -> np.ndarray:
    """Every row where this kind of trade would have been allowed."""
    name, _, direction, regime = cell
    coin = data.coins[name]
    allowed = (
        coin.eligible
        & (coin.regime == regime)
        & np.asarray(data.times >= fold.test.start)
        & np.asarray(data.times < fold.test.end - MARGIN)
        & (coin.atr[strategy.timeframe] > 0)
        & np.isfinite(coin.market.close)
    )
    if direction == LONG:
        allowed &= ~coin.longs_blocked
    return np.flatnonzero(allowed)


def _signals(
    data: Dataset,
    strategy: Strategy,
    drawn: Sequence[tuple[Cell, int, float]],
    targets: Mapping[str, float],
) -> dict[str, pd.DataFrame]:
    """Two draws at the same time for one coin are fine. Only the first can be used."""
    rows: dict[str, dict[int, dict[str, float]]] = defaultdict(dict)
    for (name, fold, direction, regime), row, distance in drawn:
        coin = data.coins[name]
        atr = float(coin.atr[strategy.timeframe][row])
        price = float(coin.market.close[row])
        values = dict.fromkeys(SIGNAL_COLUMNS, np.nan) | {
            "direction": float(direction),
            "price": price,
            "stop": price - direction * distance * atr,
            "atr": atr,
            "regime": float(regime),
            "target_r": targets[fold],
        }
        rows[name].setdefault(row, values)
    return {
        name: pd.DataFrame(
            [found[row] for row in sorted(found)], index=data.times[sorted(found)]
        )
        for name, found in rows.items()
    }
