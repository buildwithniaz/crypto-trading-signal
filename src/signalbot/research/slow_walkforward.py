"""Round 2's walk-forward testing for H1 and H3. Only training results choose variants.

It uses round 1's folds. Unlike round 1, test trades can continue into the next
test period. Training trades must still finish before testing starts, and every
trade must finish before the holdout.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date

import numpy as np
import pandas as pd

from signalbot.backtest.engine import BacktestResult, RunOptions, run_backtest
from signalbot.config import BacktestConfig
from signalbot.research.dataset import Dataset, eligible_rows
from signalbot.research.metrics import Period
from signalbot.research.walkforward import Fold, TrainScore, breakdown
from signalbot.setups.base import Strategy
from signalbot.setups.slow import SlowVariant, slow_columns

# 24 hours in case trading stops, and 1 to spare.
SPARE = pd.Timedelta(hours=25)
MIN_TRAIN_TRADES = {"H1": 30, "H3": 20}
TOPS = (10, 20)

# For each universe, the rows where each coin is in it.
Allowed = Mapping[int, Mapping[str, np.ndarray]]


@dataclass(frozen=True)
class SlowChoice:
    fold: Fold
    scores: tuple[TrainScore, ...]
    chosen: SlowVariant | None  # None means don't trade this fold


def allowed_rows(data: Dataset, lists: Mapping[date, Sequence[str]]) -> Allowed:
    """Lists are in rank order, so the first 10 are ranks 1-10."""
    found = {}
    for top in TOPS:
        if any(len(members) < top for members in lists.values()):
            raise ValueError(f"every list needs at least {top} coins")
        shorter = {month: tuple(members[:top]) for month, members in lists.items()}
        found[top] = {coin: eligible_rows(data.times, coin, shorter) for coin in data.coins}
    return found


def margin(strategy: Strategy) -> pd.Timedelta:
    """No entries this close to the end: 97 hours for H1 and 505 hours for H3."""
    return strategy.time_stop + SPARE


def slow_variants(strategy: Strategy) -> tuple[SlowVariant, ...]:
    found = tuple(v for v in strategy.variants if isinstance(v, SlowVariant))
    if len(found) != len(strategy.variants):
        raise TypeError(f"{strategy.name} isn't a round 2 strategy")
    return found


def variant_signals(
    data: Dataset,
    strategy: Strategy,
    variant: SlowVariant,
    allowed: Allowed,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, pd.DataFrame]:
    """Signals from `start` until just before `end`, with the variant's exit rules."""
    result = {}
    for coin, table in data.signals(strategy.name, variant.rule).items():
        table = table[(table.index >= start) & (table.index < end)]
        rows = data.times.get_indexer(table.index)
        if (rows < 0).any():
            raise ValueError("every signal must be on the time grid")
        table = table[allowed[variant.top][coin][rows]]
        result[coin] = table.assign(target_r=variant.target_r, **slow_columns(variant))
    return result


def train_score(
    data: Dataset,
    strategy: Strategy,
    variant: SlowVariant,
    allowed: Allowed,
    train: Period,
    config: BacktestConfig,
) -> TrainScore:
    end = train.end - margin(strategy)
    result = run_backtest(
        variant_signals(data, strategy, variant, allowed, train.start, end),
        data.markets,
        config,
        RunOptions(variant.target_r, variant.hold, train.start, end, curve=False),
    )
    # A trade that isn't settled in time would use data from the test period.
    late = [t for t in result.trades if data.times[t.settled_row] > train.end]
    if late:
        raise RuntimeError(f"{len(late)} training trades finish after the training period")
    count = len(result.trades)
    average = sum(t.r for t in result.trades) / count if count else None
    return TrainScore(variant.name, count, average, breakdown(result.trades))


def choose(strategy: Strategy, scores: Sequence[TrainScore]) -> SlowVariant | None:
    """The best average above 0 with enough trades. Ties go to the earlier variant."""
    minimum = MIN_TRAIN_TRADES[strategy.name]
    best: tuple[float, SlowVariant] | None = None
    for variant, score in zip(slow_variants(strategy), scores, strict=True):
        if score.variant != variant.name:
            raise ValueError("scores must be in variant order")
        value = score.expectancy_r
        if score.trades < minimum or value is None or value <= 0:
            continue
        if best is None or value > best[0]:
            best = (value, variant)
    return best[1] if best else None


def chosen_signals(
    data: Dataset,
    strategy: Strategy,
    allowed: Allowed,
    choices: Sequence[SlowChoice],
    last_entry: pd.Timestamp,
) -> dict[str, pd.DataFrame]:
    """Each fold's test signals, from the variant it chose."""
    parts: dict[str, list[pd.DataFrame]] = {coin: [] for coin in data.coins}
    for choice in choices:
        if choice.chosen is None:
            continue
        test = choice.fold.test
        end = min(test.end, last_entry)
        found = variant_signals(data, strategy, choice.chosen, allowed, test.start, end)
        for coin, table in found.items():
            if len(table):
                parts[coin].append(table)
    return {coin: pd.concat(tables) for coin, tables in parts.items() if tables}


def run_test(
    data: Dataset,
    strategy: Strategy,
    signals: Mapping[str, pd.DataFrame],
    folds: Sequence[Fold],
    config: BacktestConfig,
    *,
    entry_delay_bars: int = 0,
    portfolio: bool = True,
) -> BacktestResult:
    """One continuous portfolio across every test period."""
    start, end = folds[0].test.start, folds[-1].test.end
    last_entry = end - margin(strategy)
    needed = {"target_r", *slow_columns(slow_variants(strategy)[0])}
    for table in signals.values():
        if not needed <= set(table.columns):
            raise ValueError("every signal needs its variant's exit rules")
        if len(table) and not (start <= table.index[0] and table.index[-1] < last_entry):
            raise ValueError("every signal must be in the test periods, before the last entry")
    # The limits are on the signal's time, so a delay can't drop the last signals.
    # The spare hour covers the delay.
    delay = entry_delay_bars * pd.Timedelta(minutes=15)
    options = RunOptions(
        target_r=slow_variants(strategy)[0].target_r,  # each signal has its own
        time_stop=strategy.time_stop,
        entry_start=start,
        entry_end=last_entry + delay,
        entry_delay_bars=entry_delay_bars,
        portfolio=portfolio,
    )
    result = run_backtest(signals, data.markets, config, options)
    if any(data.times[trade.settled_row] > end for trade in result.trades):
        raise RuntimeError("a trade finishes after the last test period")
    equity = result.equity
    return replace(result, equity=equity[(equity.index >= start) & (equity.index <= end)])
