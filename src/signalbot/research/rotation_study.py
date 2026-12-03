"""Round 2's walk-forward testing and random portfolios for H2a and H2b.

Each training and test period is its own run that starts and ends with no
positions. Only training results choose variants. Equity carries over between
test periods.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from signalbot.backtest.rotation import (
    DAY_BARS,
    CoinEvents,
    Daily,
    RotationResult,
    period_events,
    run_rotation,
)
from signalbot.config import BacktestConfig
from signalbot.regime.classifier import Regime
from signalbot.research.dataset import Dataset
from signalbot.research.metrics import Period
from signalbot.research.resampling import p_value, sharpe
from signalbot.research.walkforward import Fold
from signalbot.setups.relative_strength import (
    SLOTS,
    Candidate,
    RotationStrategy,
    RotationVariant,
    choose_weights,
    relative_strength,
)

RANDOM_RUNS = 1000
MIN_TRAIN_DAYS = 60
MONDAY = 0

Lists = Mapping[date, Sequence[str]]
Weights = dict[str, float]


@dataclass(frozen=True)
class RotationScore:
    variant: str
    active_days: int
    sharpe: float | None
    total_return: float
    parts: Mapping[str, float]  # average share of equity each day, by part


@dataclass(frozen=True)
class RotationChoice:
    fold: Fold
    scores: tuple[RotationScore, ...]
    chosen: RotationVariant | None  # None means don't trade this fold


@dataclass(frozen=True)
class Decision:
    """What was known and chosen at one rebalance."""

    row: int
    candidates: tuple[Candidate, ...]
    weights: Weights


@dataclass(frozen=True)
class FoldRun:
    fold: Fold
    variant: RotationVariant | None
    decisions: tuple[Decision, ...]
    result: RotationResult | None  # None if it wasn't traded


@dataclass(frozen=True)
class RotationTest:
    """Every test period, including those without positions."""

    folds: tuple[FoldRun, ...]
    daily: Daily
    equity: pd.Series

    @property
    def total_return(self) -> float:
        return float(self.equity.iloc[-1] / self.equity.iloc[0] - 1)

    @property
    def ruined(self) -> bool:
        return any(item.result is not None and item.result.ruined for item in self.folds)

    def results(self) -> list[RotationResult]:
        return [item.result for item in self.folds if item.result is not None]


@dataclass(frozen=True)
class RandomPortfolios:
    sharpe: tuple[float, ...]
    before_costs: tuple[float, ...]
    p: float
    p_before_costs: float
    # Old coins that the strategy kept but a random portfolio couldn't, on
    # average for each simulation.
    missing_kept: float


# --- decisions ------------------------------------------------------------------------


def rebalance_rows(times: pd.DatetimeIndex, start: int, end: int) -> list[int]:
    """The period's first row, then every Monday at 00:00 UTC."""
    rows = np.arange(start, end)
    found = times[start:end]
    monday = (found.day_of_week == MONDAY) & (found.hour == 0) & (found.minute == 0)
    return sorted({start, *(int(row) for row in rows[np.asarray(monday)])})


def candidates(
    data: Dataset, lists: Lists, variant: RotationVariant, btc: str, row: int, *, longs_only: bool
) -> tuple[Candidate, ...]:
    """Every coin that could be chosen, using only what's known at this row."""
    time = data.times[row]
    members = lists.get(date(time.year, time.month, 1), ())
    column = f"return_{variant.days}d"
    btc_return = float(data.coins[btc].returns[column][row])
    found = []
    for rank, name in enumerate(members[: variant.top], start=1):
        if name == btc:
            continue
        coin = data.coins[name]
        score = relative_strength(float(coin.returns[column][row]), btc_return)
        if (
            np.isfinite(score)
            and coin.market.tradable[row]
            and coin.market.past_volume[row] > 0
            and coin.regime[row] not in (Regime.UNKNOWN, Regime.CHAOS)
            and not (longs_only and coin.longs_blocked[row])
        ):
            found.append(Candidate(name, score, rank))
    return tuple(found)


def decide(
    data: Dataset,
    lists: Lists,
    strategy: RotationStrategy,
    variant: RotationVariant,
    btc: str,
    row: int,
) -> Decision:
    found = candidates(data, lists, variant, btc, row, longs_only=not strategy.long_short)
    return Decision(row, found, choose_weights(found, long_short=strategy.long_short))


def run_period(
    data: Dataset,
    lists: Lists,
    strategy: RotationStrategy,
    variant: RotationVariant,
    btc: str,
    period: Period,
    config: BacktestConfig,
    *,
    equity: float | None = None,
    delay_bars: int = 0,
) -> tuple[tuple[Decision, ...], RotationResult]:
    start, end = (int(row) for row in data.times.get_indexer([period.start, period.end]))
    if start < 0 or end < 0:
        raise ValueError("the period must be on the time grid")
    decisions = tuple(
        decide(data, lists, strategy, variant, btc, row)
        for row in rebalance_rows(data.times, start, end)
    )
    result = run_rotation(
        {item.row: item.weights for item in decisions}, data.markets, config, start, end,
        long_only=not strategy.long_short, equity=equity, delay_bars=delay_bars,
    )  # fmt: skip
    return decisions, result


# --- choosing ---------------------------------------------------------------------------


def train_score(
    data: Dataset,
    lists: Lists,
    strategy: RotationStrategy,
    variant: RotationVariant,
    btc: str,
    train: Period,
    config: BacktestConfig,
) -> RotationScore:
    _, result = run_period(data, lists, strategy, variant, btc, train, config)
    daily = result.daily
    return RotationScore(
        variant.name,
        int(daily.active.sum()),
        # Losing everything can never qualify, whatever its Sharpe ratio.
        None if result.ruined else sharpe(daily.returns),
        float(result.equity[-1] / result.equity[0] - 1),
        average_parts(daily),
    )


def average_parts(daily: Daily) -> dict[str, float]:
    """Each day's average share of equity. Net = gross - slippage - fees + funding."""
    parts = {
        name: float(daily.share(getattr(daily, name)).mean())
        for name in ("net", "slippage", "fees", "funding")
    }
    parts["gross"] = parts["net"] + parts["slippage"] + parts["fees"] - parts["funding"]
    return parts


def choose(
    strategy: RotationStrategy, scores: Sequence[RotationScore]
) -> RotationVariant | None:
    """The best Sharpe ratio above 0 with enough days. Ties go to the earlier variant."""
    best: tuple[float, RotationVariant] | None = None
    for variant, score in zip(strategy.variants, scores, strict=True):
        if score.variant != variant.name:
            raise ValueError("scores must be in variant order")
        value = score.sharpe
        if score.active_days < MIN_TRAIN_DAYS or value is None or value <= 0:
            continue
        if best is None or value > best[0]:
            best = (value, variant)
    return best[1] if best else None


# --- testing -----------------------------------------------------------------------------


def run_test(
    data: Dataset,
    lists: Lists,
    strategy: RotationStrategy,
    choices: Sequence[RotationChoice],
    btc: str,
    config: BacktestConfig,
    *,
    delay_bars: int = 0,
) -> RotationTest:
    runs, money = [], config.starting_equity
    for choice in choices:
        decisions: tuple[Decision, ...] = ()
        result = None
        if choice.chosen is not None and money > 0:
            decisions, result = run_period(
                data, lists, strategy, choice.chosen, btc, choice.fold.test, config,
                equity=money, delay_bars=delay_bars,
            )  # fmt: skip
            money = float(result.equity[-1])
        runs.append(FoldRun(choice.fold, choice.chosen, decisions, result))
    daily, equity = combine(data, runs, config.starting_equity)
    return RotationTest(tuple(runs), daily, equity)


def combine(
    data: Dataset, runs: Sequence[FoldRun], money: float
) -> tuple[Daily, pd.Series]:
    """Join the test periods. Equity doesn't change in those that weren't traded."""
    names = sorted({n for run in runs if run.result for n in run.result.daily.coins})
    parts: dict[str, list[np.ndarray]] = {
        name: [] for name in ("start_equity", "net", "slippage", "fees", "funding", "active")
    }
    coins: dict[str, list[np.ndarray]] = {name: [] for name in names}
    curve = []
    for run in runs:
        start, end = data.times.get_indexer([run.fold.test.start, run.fold.test.end])
        days = (end - start) // DAY_BARS
        zeros = np.zeros(days)
        if run.result is None:
            values = np.full(end - start + 1, money)
            for name, found in parts.items():
                if name == "start_equity":
                    found.append(np.full(days, money))
                else:
                    found.append(np.zeros(days, dtype=bool) if name == "active" else zeros)
        else:
            values = run.result.equity
            for name, found in parts.items():
                found.append(getattr(run.result.daily, name))
        for name, found in coins.items():
            found.append(run.result.daily.coins.get(name, zeros) if run.result else zeros)
        # A period's last row is also the next one's first, with the same value.
        curve.append(values[:-1])
        money = float(values[-1])
    daily = Daily(
        **{name: np.concatenate(found) for name, found in parts.items()},
        coins={name: np.concatenate(found) for name, found in coins.items()},
    )
    first, last = runs[0].fold.test.start, runs[-1].fold.test.end
    index = data.times[(data.times >= first) & (data.times <= last)]
    return daily, pd.Series(np.concatenate([*curve, [money]]), index=index)


# --- random portfolios ---------------------------------------------------------------------


def random_weights(
    decisions: Sequence[Decision], random: np.random.Generator
) -> tuple[list[Weights], int]:
    """Random coins for one period, with the same numbers and sizes as the strategy.

    Each side keeps as many of its old coins as the strategy did. Also returns
    how many it couldn't keep, because they weren't allowed any more.
    """
    found: list[Weights] = []
    missing = 0
    real: Weights = {}
    old: Weights = {}
    for decision in decisions:
        allowed = [item.symbol for item in decision.candidates]
        sides = {}
        for side in (1, -1):
            members = [name for name, weight in decision.weights.items() if weight * side > 0]
            kept = sum(real.get(name, 0.0) * side > 0 for name in members)
            sides[side] = (len(members), kept)
        chosen: dict[int, list[str]] = {}
        # Keep old coins on both sides first, so neither can take the other's.
        for side, (_, kept) in sides.items():
            able = [name for name in allowed if old.get(name, 0.0) * side > 0]
            count = min(kept, len(able))
            missing += kept - count
            chosen[side] = [str(name) for name in random.choice(able, count, replace=False)]
        for side, (wanted, _) in sides.items():
            taken = {name for members in chosen.values() for name in members}
            free = [name for name in allowed if name not in taken]
            # The strategy's other coins are new on this side, so prefer those.
            new = [name for name in free if old.get(name, 0.0) * side <= 0]
            rest = [name for name in free if name not in new]
            need = wanted - len(chosen[side])
            order = [*random.permutation(new), *random.permutation(rest)]
            chosen[side] += [str(name) for name in order[:need]]
            if len(chosen[side]) != wanted:
                raise RuntimeError("there aren't enough coins for a random portfolio")
        size = max((abs(weight) for weight in decision.weights.values()), default=0.0)
        weights = {name: side * size for side, names in chosen.items() for name in names}
        if any(abs(abs(weight) - size) > 0 for weight in decision.weights.values()):
            raise ValueError("every position must be the same size")
        if len(weights) != len(decision.weights) or len(chosen[1]) > SLOTS:
            raise RuntimeError("a random portfolio doesn't match the strategy")
        found.append(weights)
        real, old = decision.weights, weights
    return found, missing


def random_portfolios(
    data: Dataset,
    strategy: RotationStrategy,
    test: RotationTest,
    config: BacktestConfig,
    runs: int = RANDOM_RUNS,
    seed: int = 0,
) -> RandomPortfolios | None:
    """The same rebalances, position counts, sizes and costs, with random coins.

    None if the strategy has no Sharpe ratio.
    """
    net, gross = sharpe(test.daily.returns), sharpe(test.daily.before_costs)
    if net is None or gross is None:
        return None
    traded = [item for item in test.folds if item.result is not None]
    events: list[dict[str, CoinEvents]] = []
    spans = []
    for item in traded:
        start, end = data.times.get_indexer([item.fold.test.start, item.fold.test.end])
        names = {c.symbol for decision in item.decisions for c in decision.candidates}
        events.append(period_events(data.markets, names, int(start), int(end)))
        spans.append((int(start), int(end)))

    before = []
    after = []
    missing = 0
    position = {item.fold.name: number for number, item in enumerate(traded)}
    for number in range(runs):
        random = np.random.default_rng([seed, number])
        money = config.starting_equity
        returns, costless = [], []
        for item in test.folds:
            days = (item.fold.test.end - item.fold.test.start) // pd.Timedelta(days=1)
            if item.result is None or money <= 0:
                returns.append(np.zeros(days))
                costless.append(np.zeros(days))
                continue
            weights, lost = random_weights(item.decisions, random)
            missing += lost
            index = position[item.fold.name]
            result = run_rotation(
                {d.row: w for d, w in zip(item.decisions, weights, strict=True)},
                data.markets, config, *spans[index],
                long_only=not strategy.long_short, equity=money, curve=False,
                events=events[index],
            )  # fmt: skip
            money = float(result.equity[-1])
            returns.append(result.daily.returns)
            costless.append(result.daily.before_costs)
        after.append(sharpe(np.concatenate(returns)) or 0.0)
        before.append(sharpe(np.concatenate(costless)) or 0.0)
    return RandomPortfolios(
        tuple(after),
        tuple(before),
        p_value(net, after),
        p_value(gross, before),
        missing / runs,
    )
