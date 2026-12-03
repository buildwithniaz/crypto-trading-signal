"""Random entries for H1 and H3 that always match the strategy's trade count.

Trades whose signals are close together form a group, and every trade in a group moves
by the same amount of time. This keeps trades that happen together in different coins
together in the random versions too. The method is fixed in
docs/phase-2-round-2-grouped-matching-draft.md, approved in commit 8800b9f.

Random trades aren't in a shared portfolio, so one can't stop another. Every one
already passed the same entry rules.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signalbot.backtest.engine import RunOptions, try_entry
from signalbot.backtest.trade import Trade
from signalbot.config import BacktestConfig
from signalbot.features.timeframes import BAR
from signalbot.research.dataset import CoinResearch, Dataset
from signalbot.research.metrics import Period
from signalbot.research.resampling import lower_average, p_value
from signalbot.research.walkforward import Fold
from signalbot.setups.base import LONG, SHORT, Strategy
from signalbot.setups.slow import SlowVariant, slow_columns

RANDOM_RUNS = 1000
MIN_TIMES = 30  # the fewest possible shifts for each group
GROUP_WINDOW = pd.Timedelta(hours=24)  # from the group's first signal, never extended
STEP = pd.Timedelta(hours=4) // BAR  # rows in one 4h step
DAY = pd.Timedelta(days=1)


@dataclass(frozen=True)
class MatchedResult:
    """None for both tests means a group didn't have enough possible shifts."""

    expectancies: tuple[float, ...]  # one for each simulation
    trades: int  # the same in every simulation
    p: float | None
    lower_excess: float | None  # 5th percentile of R above the matched average
    groups: int
    largest_group: int
    grouped_trades: int  # trades in groups of two or more
    any_regime: int  # groups that needed the wider regime search
    unmatched: int  # groups that still had too few shifts
    fewest_shifts: int  # the smallest number of possible shifts for any group
    highest_slippage: float

    @property
    def average_group(self) -> float:
        return self.trades / self.groups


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

    def possible(number: int, any_regime: bool) -> dict[int, Trade]:
        trade = trades[number]
        fold = fold_of(trade, folds)
        variant = choices[fold.name]
        eligible = allowed[variant.top][trade.entry.symbol]
        coin = data.coins[trade.entry.symbol]
        return _possible(
            data, coin, strategy, trade, fold, variant, eligible, last_entry, config, any_regime
        )

    groups = make_groups(trades, folds)
    for number, group in enumerate(groups):
        shifts, found, widened = group_shifts(
            [trades[n].entry.row for n in group], lambda wide: [possible(n, wide) for n in group]
        )
        wider += widened
        # The same rules, size and exits must give exactly the same trade.
        for n, options in zip(group, found, strict=True):
            own = options.get(trades[n].entry.row)
            if own is None or own.r != trades[n].r:
                raise RuntimeError("a real trade doesn't match its own random entry")
        fewest = min(fewest, len(shifts))
        if len(shifts) < MIN_TIMES:
            unmatched += 1
            continue
        # Simulation s uses draw s for every trade in the group.
        picks = np.random.default_rng([seed, number]).choice(len(shifts), size=runs)
        for n, options in zip(group, found, strict=True):
            trade = trades[n]
            chosen = [options[trade.entry.row + int(shift)] for shift in shifts]
            highest = max([highest, *(item.highest_slippage for item in chosen)])
            drawn = np.array([item.r for item in chosen])[picks]
            sums += drawn
            day = (trade.entry.signal_time - period.start) // DAY
            totals[day] += trade.r - drawn.mean()
            counts[day] += 1
    sizes = [len(group) for group in groups]
    shared = {
        "groups": len(groups),
        "largest_group": max(sizes),
        "grouped_trades": sum(size for size in sizes if size > 1),
        "any_regime": wider,
        "unmatched": unmatched,
        "fewest_shifts": fewest,
        "highest_slippage": highest,
    }
    if unmatched:
        return MatchedResult((), len(trades), None, None, **shared)
    expectancies = sums / len(trades)
    real = sum(trade.r for trade in trades) / len(trades)
    return MatchedResult(
        tuple(float(value) for value in expectancies),
        len(trades),
        p_value(real, expectancies),
        lower_average(totals, counts),
        **shared,
    )


def make_groups(trades: Sequence[Trade], folds: Sequence[Fold]) -> list[list[int]]:
    """Trade numbers, in groups ordered by time. Only signal times, coins and folds count.

    The first trade without a group starts one. Later trades join it if their signal is
    less than 24 hours after the first one's, in the same fold.
    """
    order = sorted(
        range(len(trades)),
        key=lambda n: (trades[n].entry.signal_time, trades[n].entry.symbol, n),
    )
    groups: list[list[int]] = []
    first, fold = None, None
    for number in order:
        time = trades[number].entry.signal_time
        own = fold_of(trades[number], folds).name
        if groups and own == fold and time - first < GROUP_WINDOW:  # type: ignore[operator]
            groups[-1].append(number)
        else:
            groups.append([number])
            first, fold = time, own
    return groups


def common_shifts(rows: Sequence[int], options: Sequence[Collection[int]]) -> np.ndarray:
    """Shifts in rows that put every trade on one of its own possible times, in order."""
    shared: set[int] | None = None
    for row, found in zip(rows, options, strict=True):
        shifts = {int(other) - int(row) for other in found}
        shared = shifts if shared is None else shared & shifts
    found = np.array(sorted(shared or ()), dtype=int)
    if (found % STEP).any():
        raise ValueError("a shift isn't a whole number of 4h steps")
    return found


def group_shifts(
    rows: Sequence[int], possible: Callable[[bool], list[dict[int, Trade]]]
) -> tuple[np.ndarray, list[dict[int, Trade]], bool]:
    """The group's shifts and each trade's possible trades, by row.

    With too few shifts, any permitted regime is allowed for every trade in the group.
    """
    found = possible(False)
    shifts = common_shifts(rows, found)
    if len(shifts) >= MIN_TIMES:
        return shifts, found, False
    found = possible(True)
    return common_shifts(rows, found), found, True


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
