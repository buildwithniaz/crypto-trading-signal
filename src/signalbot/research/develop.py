"""Step 9: run and log every development test. Never uses holdout data.

Every test is recorded in the trial log before it starts. Delayed entry and
higher slippage are reruns of the same variants, so they use the same trial and
only change `details`.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

from signalbot.backtest.engine import BacktestResult
from signalbot.config import BacktestConfig
from signalbot.research.baselines import RANDOM_RUNS, RandomResult, random_entries
from signalbot.research.dataset import Dataset
from signalbot.research.metrics import Metrics, Period, by_group, calculate
from signalbot.research.promotion import Check, development_checks
from signalbot.research.trials import Trial, TrialLog
from signalbot.research.walkforward import (
    Filter,
    Fold,
    FoldChoice,
    Select,
    TrainScore,
    apply_filter,
    choose,
    chosen_signals,
    final_training,
    has_funding,
    has_oi,
    keep_all,
    make_folds,
    run_test,
    train_score,
)
from signalbot.setups.base import Strategy

log = logging.getLogger(__name__)

# OI starts in late November 2024. These folds have it for all of their training.
OI_START = pd.Timestamp("2024-12-01", tz="UTC")
SLIPPAGE_TESTS = (2.0, 3.0)


@dataclass(frozen=True)
class RunInfo:
    """Saved with every trial, to identify the exact inputs."""

    rules: str
    settings: str
    details: Mapping[str, Any]  # data fingerprint, code version and so on


@dataclass(frozen=True)
class Outcome:
    result: BacktestResult
    metrics: Metrics
    period: Period


@dataclass(frozen=True)
class Comparison:
    """One filter, on one set of coins, folds and signals."""

    group: str
    chosen: Filter
    choices: tuple[FoldChoice, ...]
    metrics: Metrics


@dataclass
class StrategyStudy:
    strategy: Strategy
    choices: tuple[FoldChoice, ...]
    final_scores: tuple[TrainScore, ...]
    final_variant: str | None
    main: Outcome
    unlimited: Outcome  # without portfolio limits
    delayed: Outcome
    slippage: dict[float, Outcome]
    folds: dict[str, Metrics]
    random: RandomResult | None
    checks: list[Check]
    comparisons: list[Comparison] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)


class Study:
    def __init__(
        self,
        data: Dataset,
        config: BacktestConfig,
        trials: TrialLog,
        info: RunInfo,
        oi_coins: frozenset[str],
        random_runs: int = RANDOM_RUNS,
    ) -> None:
        self.data = data
        self.config = config
        self.trials = trials
        self.info = info
        self.oi_coins = oi_coins
        self.random_runs = random_runs
        self.folds = make_folds()

    def run(self, strategy: Strategy) -> StrategyStudy:
        log.info("%s: choosing variants", strategy.name)
        choices, final_scores = self._select(strategy, "walk-forward", self.folds, final=True)
        final = choose(strategy, final_scores)
        signals = chosen_signals(self.data, strategy, choices)

        def test(
            purpose: str, config: BacktestConfig | None = None, **options: Any
        ) -> Outcome:
            return self._test(
                strategy, choices, signals, purpose, self.folds, config, **options
            )

        main = test("walk-forward test")
        unlimited = test("without portfolio limits", portfolio=False)
        delayed = test("entry 15 minutes later", entry_delay_bars=1)
        slippage = {
            multiple: test(
                f"{multiple:g}x slippage",
                self.config.model_copy(update={"slippage_multiplier": multiple}),
            )
            for multiple in SLIPPAGE_TESTS
        }
        folds = self._fold_metrics(main)
        random = self._random(strategy, choices, main)
        checks = development_checks(
            main.metrics,
            list(folds.values()),
            random.threshold if random else None,
            delayed.metrics,
            final.name if final else None,
        )
        study = StrategyStudy(
            strategy, choices, final_scores, final.name if final else None, main,
            unlimited, delayed, slippage, folds, random, checks,
        )  # fmt: skip
        study.comparisons = self._compare(strategy)
        return study

    # --- choosing variants ---------------------------------------------------------

    def _select(
        self,
        strategy: Strategy,
        purpose: str,
        folds: Sequence[Fold],
        chosen: Filter = Filter.NONE,
        select: Select = keep_all,
        *,
        final: bool = False,
    ) -> tuple[tuple[FoldChoice, ...], tuple[TrainScore, ...]]:
        """Score every variant on every training period, then choose for each fold.

        With `final`, also score the last 6 months before the holdout.
        """
        periods = {fold.name: fold.train for fold in folds}
        if final:
            periods["final"] = final_training()
        scores: dict[str, list[TrainScore]] = {name: [] for name in periods}
        for variant in strategy.variants:
            trial = self._trial(strategy, variant.name, chosen)
            details = self._details(f"{purpose}: training", periods=list(periods))
            with self.trials.record(trial, details) as result:
                for name, period in periods.items():
                    score = train_score(
                        self.data, strategy, variant, period, self.config, select
                    )
                    scores[name].append(score)
                    result[name] = {
                        "trades": score.trades, "expectancy_r": score.expectancy_r,
                        # Diagnostics only. `choose` never uses these.
                        **(asdict(score.breakdown) if score.breakdown else {}),
                    }  # fmt: skip
        choices = tuple(
            FoldChoice(fold, tuple(scores[fold.name]), choose(strategy, scores[fold.name]))
            for fold in folds
        )
        return choices, tuple(scores.get("final", ()))

    # --- testing -------------------------------------------------------------------

    def _test(
        self,
        strategy: Strategy,
        choices: Sequence[FoldChoice],
        signals: Mapping[str, pd.DataFrame],
        purpose: str,
        folds: Sequence[Fold],
        config: BacktestConfig | None = None,
        chosen: Filter = Filter.NONE,
        **options: Any,
    ) -> Outcome:
        config = config or self.config
        period = Period(folds[0].test.start, folds[-1].test.end)
        details = self._details(
            purpose,
            chosen={c.fold.name: c.chosen.name if c.chosen else None for c in choices},
            slippage_multiplier=config.slippage_multiplier,
            **options,
        )
        # This tests the whole selection process, so it isn't a single variant.
        trial = self._trial(strategy, "walk-forward selection", chosen)

        def work() -> Outcome:
            result = run_test(self.data, strategy, signals, folds, config, **options)
            return Outcome(result, calculate(result.trades, result.equity, period), period)

        return self._record(trial, details, work)

    def _record(
        self, trial: Trial, details: Mapping[str, Any], work: Callable[[], Outcome]
    ) -> Outcome:
        with self.trials.record(trial, details) as result:
            outcome = work()
            metrics = outcome.metrics
            result |= {
                "trades": metrics.trades,
                "expectancy_r": metrics.expectancy_r,
                "profit_factor": metrics.profit_factor,
                "max_drawdown": metrics.max_drawdown,
                # Only for checking the results.
                "highest_slippage": max(
                    (trade.highest_slippage for trade in outcome.result.trades), default=None
                ),
            }
        return outcome

    def _fold_metrics(self, outcome: Outcome) -> dict[str, Metrics]:
        """Every fold, including those without trades."""
        found: dict[str, Metrics] = {}
        for fold in self.folds:
            chosen = [
                t for t in outcome.result.trades
                if fold.test.start <= t.entry_time < fold.test.end
            ]  # fmt: skip
            found |= by_group(
                outcome.result.trades, {fold.name: chosen}, self.data.markets, self.config,
                fold.test,
            )  # fmt: skip
        return found

    def _random(
        self, strategy: Strategy, choices: Sequence[FoldChoice], main: Outcome
    ) -> RandomResult | None:
        trades = main.result.trades
        if not trades:
            return None
        log.info("%s: %d random simulations", strategy.name, self.random_runs)
        distances = []
        for trade in trades:
            table = self.data.coins[trade.entry.symbol]
            # The signal's own stop distance in ATR, before the entry price was known.
            row = int(self.data.times.get_indexer([trade.entry.signal_time])[0])
            atr = float(table.atr[strategy.timeframe][row])
            price = float(table.market.close[row])
            distances.append(abs(price - trade.entry.stop) / atr)
        targets = {c.fold.name: c.chosen.target_r for c in choices if c.chosen}
        trial = self._trial(strategy, "random entries", Filter.NONE)
        details = self._details("random-entry baseline", runs=self.random_runs, seed=0)
        with self.trials.record(trial, details) as result:
            found = random_entries(
                self.data, strategy, trades, distances, targets, self.folds, self.config,
                runs=self.random_runs,
            )  # fmt: skip
            result |= {
                "threshold": found.threshold,
                "unmatched": found.unmatched,
                "highest_slippage": found.highest_slippage,
            }
        return found

    # --- funding and OI ---------------------------------------------------------------

    def _compare(self, strategy: Strategy) -> list[Comparison]:
        """Run each filter with its own variant choices.

        Within each group, every filter uses the same coins, folds and signals.
        These can't be promoted.
        """
        log.info("%s: funding and OI comparisons", strategy.name)
        oi_folds = [fold for fold in self.folds if fold.train.start >= OI_START]
        found: list[Comparison] = []

        def in_oi(coin: str, table: pd.DataFrame) -> pd.DataFrame:
            return table if coin in self.oi_coins else table.iloc[:0]

        def funding_known(_: str, table: pd.DataFrame) -> pd.DataFrame:
            return table[has_funding(table)]

        def both_known(coin: str, table: pd.DataFrame) -> pd.DataFrame:
            table = in_oi(coin, table)
            return table[has_funding(table) & has_oi(table)]

        everything = (Filter.NONE, Filter.FUNDING, Filter.OI, Filter.BOTH)
        groups: list[tuple[str, Sequence[Fold], Select, tuple[Filter, ...]]] = [
            ("Funding, all coins, all signals", self.folds, keep_all, everything[:2]),
            ("Funding, all coins, only signals with funding", self.folds, funding_known,
             everything[:2]),
            ("OI coins, all signals", oi_folds, in_oi, everything),
            ("OI coins, only signals with funding and OI", oi_folds, both_known, everything),
        ]  # fmt: skip
        for name, folds, base, filters in groups:
            for chosen in filters:
                select = _filtered(strategy, base, chosen)
                purpose = f"comparison: {name}"
                choices, _ = self._select(strategy, purpose, folds, chosen, select)
                signals = chosen_signals(self.data, strategy, choices, select)
                outcome = self._test(
                    strategy, choices, signals, purpose, folds, chosen=chosen
                )
                found.append(Comparison(name, chosen, choices, outcome.metrics))
        return found

    # --- trial log ------------------------------------------------------------------

    def _trial(self, strategy: Strategy, variant: str, chosen: Filter) -> Trial:
        return Trial(
            strategy.name, variant, chosen.value, self.info.rules, self.info.settings
        )

    def _details(self, purpose: str, **extra: Any) -> dict[str, Any]:
        return {"purpose": purpose, **self.info.details, **extra}


def _filtered(strategy: Strategy, base: Select, chosen: Filter) -> Select:
    def select(coin: str, table: pd.DataFrame) -> pd.DataFrame:
        return apply_filter(base(coin, table), strategy.name, chosen)

    return select
