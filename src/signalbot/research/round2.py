"""Round 2: run and log every development test. Never uses holdout data.

Every test is recorded in the trial log before it starts. Delayed orders and
higher slippage are reruns of the same variants, so they use the same trial and
only change `details`. Variants that weren't chosen never run on test periods.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from signalbot.backtest.engine import BacktestResult
from signalbot.backtest.rotation import DAY_BARS
from signalbot.config import BacktestConfig
from signalbot.research import rotation_study, slow_walkforward
from signalbot.research.buyhold import HoldResult
from signalbot.research.dataset import Dataset
from signalbot.research.matched import RANDOM_RUNS, MatchedResult, fold_of, matched_entries
from signalbot.research.metrics import Metrics, Period, by_group, calculate, max_drawdown
from signalbot.research.promotion import Check
from signalbot.research.resampling import beta, lower_alpha, sharpe
from signalbot.research.rotation_study import (
    Lists,
    RandomPortfolios,
    RotationChoice,
    RotationScore,
    RotationTest,
    random_portfolios,
)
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
from signalbot.research.slow_walkforward import SlowChoice, allowed_rows, slow_variants
from signalbot.research.trials import Trial, TrialLog
from signalbot.research.walkforward import (
    Filter,
    Fold,
    TrainScore,
    final_training,
    make_folds,
)
from signalbot.setups.base import Strategy
from signalbot.setups.relative_strength import RotationStrategy

log = logging.getLogger(__name__)

SLIPPAGE_TESTS = (2.0, 3.0)
SELECTION = "walk-forward selection"  # tests the whole process, so it isn't one variant


@dataclass(frozen=True)
class RunInfo:
    """Saved with every trial, to identify the exact inputs and the plan."""

    rules: str
    settings: str
    details: Mapping[str, Any]


@dataclass(frozen=True)
class TradeOutcome:
    result: BacktestResult
    metrics: Metrics
    period: Period


@dataclass(frozen=True)
class TradeStudy:
    strategy: Strategy
    choices: tuple[SlowChoice, ...]
    final_scores: tuple[TrainScore, ...]
    final_variant: str | None
    main: TradeOutcome
    unlimited: TradeOutcome  # without portfolio limits
    delayed: TradeOutcome
    slippage: Mapping[float, TradeOutcome]
    folds: Mapping[str, Metrics]
    random: MatchedResult | None
    checks: tuple[Check, ...]

    @property
    def name(self) -> str:
        return self.strategy.name

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)


@dataclass(frozen=True)
class PortfolioStudy:
    strategy: RotationStrategy
    choices: tuple[RotationChoice, ...]
    final_scores: tuple[RotationScore, ...]
    final_variant: str | None
    main: RotationTest
    delayed: RotationTest
    slippage: Mapping[float, RotationTest]
    random: RandomPortfolios | None
    results: RotationResults
    checks: tuple[Check, ...]

    @property
    def name(self) -> str:
        return self.strategy.name

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)


class Round2:
    def __init__(
        self,
        data: Dataset,
        lists: Lists,
        config: BacktestConfig,
        trials: TrialLog,
        info: RunInfo,
        btc: str,
        btc_hold: HoldResult,
        random_runs: int = RANDOM_RUNS,
    ) -> None:
        self.data, self.lists, self.config = data, lists, config
        self.trials, self.info = trials, info
        self.btc, self.btc_hold = btc, btc_hold
        self.random_runs = random_runs
        self.folds = make_folds()
        self.allowed = allowed_rows(data, lists)
        self.period = Period(self.folds[0].test.start, self.folds[-1].test.end)

    def _periods(self) -> dict[str, Period]:
        return {**{fold.name: fold.train for fold in self.folds}, "final": final_training()}

    # --- H1 and H3 -------------------------------------------------------------------

    def run_trades(self, strategy: Strategy) -> TradeStudy:
        log.info("%s: choosing variants", strategy.name)
        choices, final_scores = self._train_trades(strategy)
        final = slow_walkforward.choose(strategy, final_scores)
        last_entry = self.period.end - slow_walkforward.margin(strategy)
        signals = slow_walkforward.chosen_signals(
            self.data, strategy, self.allowed, choices, last_entry
        )

        def test(purpose: str, multiple: float | None = None, **options: Any) -> TradeOutcome:
            config = self._with_slippage(multiple)
            details = self._test_details(purpose, choices, config, options)
            with self.trials.record(self._trial(strategy.name, SELECTION), details) as result:
                found = slow_walkforward.run_test(
                    self.data, strategy, signals, self.folds, config, **options
                )
                metrics = calculate(found.trades, found.equity, self.period)
                result |= {
                    "trades": metrics.trades,
                    "gross_r": metrics.average_gross_r,
                    "slippage_r": metrics.slippage_r,
                    "fees_r": metrics.fees_r,
                    "funding_r": metrics.funding_r,
                    "expectancy_r": metrics.expectancy_r,
                    "profit_factor": metrics.profit_factor,
                    "max_drawdown": metrics.max_drawdown,
                    "highest_slippage": max(
                        (trade.highest_slippage for trade in found.trades), default=None
                    ),
                }
            return TradeOutcome(found, metrics, self.period)

        main = test("round 2 walk-forward test")
        unlimited = test("without portfolio limits", portfolio=False)
        delayed = test("entry 15 minutes later", entry_delay_bars=1)
        slippage = {m: test(f"{m:g}x slippage", m) for m in SLIPPAGE_TESTS}
        folds = self._fold_metrics(main)
        random = self._random_trades(strategy, choices, main, last_entry)
        trades = main.result.trades
        by_coin: dict[str, list[float]] = {}
        by_fold: dict[str, list[float]] = {}
        for trade in trades:
            by_coin.setdefault(trade.entry.symbol, []).append(trade.r)
            by_fold.setdefault(fold_of(trade, self.folds).name, []).append(trade.r)
        checks = trade_checks(
            strategy.name,
            TradeResults(
                combined=main.metrics,
                folds=list(folds.values()),
                p=random.p if random else None,
                lower_excess=random.lower_excess if random else None,
                delayed=delayed.metrics,
                double_slippage=slippage[2.0].metrics,
                without_coin=without_best_group(by_coin),
                without_fold=without_best_group(by_fold),
                final_variant=final.name if final else None,
            ),
        )
        return TradeStudy(
            strategy, choices, final_scores, final.name if final else None, main, unlimited,
            delayed, slippage, folds, random, tuple(checks),
        )  # fmt: skip

    def _train_trades(
        self, strategy: Strategy
    ) -> tuple[tuple[SlowChoice, ...], tuple[TrainScore, ...]]:
        scores: dict[str, list[TrainScore]] = {name: [] for name in self._periods()}
        for variant in slow_variants(strategy):
            details = self._details("round 2 training", periods=list(scores))
            trial = self._trial(strategy.name, variant.name)
            with self.trials.record(trial, details) as result:
                for name, period in self._periods().items():
                    score = slow_walkforward.train_score(
                        self.data, strategy, variant, self.allowed, period, self.config
                    )
                    scores[name].append(score)
                    result[name] = {
                        "trades": score.trades,
                        "expectancy_r": score.expectancy_r,
                        # Only shown in the report. They never choose a variant.
                        **(asdict(score.breakdown) if score.breakdown else {}),
                    }
        choices = tuple(
            SlowChoice(
                fold,
                tuple(scores[fold.name]),
                slow_walkforward.choose(strategy, scores[fold.name]),
            )
            for fold in self.folds
        )
        return choices, tuple(scores["final"])

    def _fold_metrics(self, outcome: TradeOutcome) -> dict[str, Metrics]:
        """Trades count in the fold they entered, even if they finished in the next."""
        trades = outcome.result.trades
        found: dict[str, Metrics] = {}
        for fold in self.folds:
            chosen = [t for t in trades if fold_of(t, self.folds) == fold]
            found |= by_group(
                trades, {fold.name: chosen}, self.data.markets, self.config, fold.test
            )
        return found

    def _random_trades(
        self,
        strategy: Strategy,
        choices: Sequence[SlowChoice],
        main: TradeOutcome,
        last_entry: pd.Timestamp,
    ) -> MatchedResult | None:
        if not main.result.trades:
            return None
        log.info("%s: %d random simulations", strategy.name, self.random_runs)
        details = self._details("matched random entries", runs=self.random_runs, seed=0)
        trial = self._trial(strategy.name, "random entries")
        with self.trials.record(trial, details) as result:
            found = matched_entries(
                self.data, strategy, main.result.trades,
                {c.fold.name: c.chosen for c in choices if c.chosen},
                self.allowed, self.folds, last_entry, self.config, runs=self.random_runs,
            )  # fmt: skip
            result |= {
                "trades_in_every_simulation": found.trades,
                "p": found.p,
                "lower_excess": found.lower_excess,
                "median": float(np.median(found.expectancies)) if found.expectancies else None,
                "groups": found.groups,
                "largest_group": found.largest_group,
                "grouped_trades": found.grouped_trades,
                "any_regime_groups": found.any_regime,
                "unmatched_groups": found.unmatched,
                "fewest_shifts": found.fewest_shifts,
                "highest_slippage": found.highest_slippage,
            }
        return found

    # --- H2a and H2b -----------------------------------------------------------------------

    def run_rotation(self, strategy: RotationStrategy) -> PortfolioStudy:
        log.info("%s: choosing variants", strategy.name)
        choices, final_scores = self._train_rotation(strategy)
        final = rotation_study.choose(strategy, final_scores)

        def test(purpose: str, multiple: float | None = None, **options: Any) -> RotationTest:
            config = self._with_slippage(multiple)
            details = self._test_details(purpose, choices, config, options)
            with self.trials.record(self._trial(strategy.name, SELECTION), details) as result:
                found = rotation_study.run_test(
                    self.data, self.lists, strategy, choices, self.btc, config, **options
                )
                runs = found.results()
                result |= {
                    "total_return": found.total_return,
                    "sharpe": sharpe(found.daily.returns),
                    "active_days": int(found.daily.active.sum()),
                    "max_drawdown": max_drawdown(found.equity),
                    "parts": rotation_study.average_parts(found.daily),
                    "orders": sum(run.orders for run in runs),
                    "rebalances": sum(run.rebalances for run in runs),
                    "turnover": sum(run.turnover for run in runs),
                    "highest_exposure": max((run.highest_exposure for run in runs), default=0.0),
                    "highest_slippage": max((run.highest_slippage for run in runs), default=None),
                    "ruined": found.ruined,
                }
            return found

        main = test("round 2 walk-forward test")
        delayed = test("orders 15 minutes later", delay_bars=1)
        slippage = {m: test(f"{m:g}x slippage", m) for m in SLIPPAGE_TESTS}
        random = self._random_rotation(strategy, main)
        results = self._rotation_results(
            strategy, main, delayed, slippage[2.0], random, final.name if final else None
        )
        return PortfolioStudy(
            strategy, choices, final_scores, final.name if final else None, main, delayed,
            slippage, random, results, tuple(rotation_checks(results)),
        )  # fmt: skip

    def _train_rotation(
        self, strategy: RotationStrategy
    ) -> tuple[tuple[RotationChoice, ...], tuple[RotationScore, ...]]:
        scores: dict[str, list[RotationScore]] = {name: [] for name in self._periods()}
        for variant in strategy.variants:
            details = self._details("round 2 training", periods=list(scores))
            trial = self._trial(strategy.name, variant.name)
            with self.trials.record(trial, details) as result:
                for name, period in self._periods().items():
                    score = rotation_study.train_score(
                        self.data, self.lists, strategy, variant, self.btc, period, self.config
                    )
                    scores[name].append(score)
                    result[name] = {
                        "active_days": score.active_days,
                        "sharpe": score.sharpe,
                        "total_return": score.total_return,
                        "parts": dict(score.parts),
                    }
        choices = tuple(
            RotationChoice(
                fold,
                tuple(scores[fold.name]),
                rotation_study.choose(strategy, scores[fold.name]),
            )
            for fold in self.folds
        )
        return choices, tuple(scores["final"])

    def _random_rotation(
        self, strategy: RotationStrategy, main: RotationTest
    ) -> RandomPortfolios | None:
        if sharpe(main.daily.returns) is None:
            return None
        log.info("%s: %d random portfolios", strategy.name, self.random_runs)
        details = self._details("random coins", runs=self.random_runs, seed=0)
        trial = self._trial(strategy.name, "random entries")
        with self.trials.record(trial, details) as result:
            found = random_portfolios(
                self.data, strategy, main, self.config, runs=self.random_runs
            )
            if found is not None:
                result |= {
                    "p": found.p,
                    "p_before_costs": found.p_before_costs,
                    "median_sharpe": float(np.median(found.sharpe)),
                    "missing_kept": found.missing_kept,
                }
        return found

    def _rotation_results(
        self,
        strategy: RotationStrategy,
        main: RotationTest,
        delayed: RotationTest,
        double: RotationTest,
        random: RandomPortfolios | None,
        final: str | None,
    ) -> RotationResults:
        returns = main.daily.returns
        btc_returns = self.btc_returns()
        fold_returns: list[FoldReturn] = []
        traded: dict[str, tuple[float, slice]] = {}
        for run, days in zip(main.folds, self.fold_days(), strict=True):
            change = 0.0
            if run.result is not None:
                change = float(run.result.equity[-1] / run.result.equity[0] - 1)
                traded[run.fold.name] = (change, days)
            fold_returns.append(FoldReturn(change, int(main.daily.active[days].sum())))
        details = self._details("return not explained by BTC, and results without the best coin "
                                "or fold", seed=0)  # fmt: skip
        with self.trials.record(self._trial(strategy.name, SELECTION), details) as result:
            alpha = lower_alpha(returns, btc_returns)
            coins = {
                name: main.daily.share(values) for name, values in main.daily.coins.items()
            }
            without_coin: LeaveOneOut = without_best_coin(returns, coins)
            without_fold: LeaveOneOut = without_best_days(returns, traded)
            result |= {
                "lower_alpha": alpha,
                "beta": beta(returns, btc_returns),
                "without_coin": asdict(without_coin),
                "without_fold": asdict(without_fold),
            }
        return RotationResults(
            long_short=strategy.long_short,
            total_return=main.total_return,
            sharpe=sharpe(returns),
            active_days=int(main.daily.active.sum()),
            ruined=main.ruined,
            folds=fold_returns,
            p=random.p if random else None,
            p_before_costs=random.p_before_costs if random else None,
            lower_alpha=alpha,
            delayed_sharpe=None if delayed.ruined else sharpe(delayed.daily.returns),
            double_slippage_return=double.total_return,
            without_coin=without_coin,
            without_fold=without_fold,
            max_drawdown=max_drawdown(main.equity),
            btc_max_drawdown=self.btc_hold.max_drawdown,
            btc_sharpe=sharpe(self.btc_hold_returns()),
            beta=beta(returns, btc_returns),
            final_variant=final,
        )

    def fold_days(self) -> list[slice]:
        """Each fold's test days."""
        day = pd.Timedelta(days=1)
        start = self.period.start
        return [
            slice((f.test.start - start) // day, (f.test.end - start) // day) for f in self.folds
        ]

    def btc_returns(self) -> np.ndarray:
        """BTC's daily price returns, without any costs or funding."""
        first, last = self.data.times.get_indexer([self.period.start, self.period.end])
        prices = self.data.coins[self.btc].market.last_close[first : last + 1 : DAY_BARS]
        return prices[1:] / prices[:-1] - 1

    def btc_hold_returns(self) -> np.ndarray:
        """Buy-and-hold's daily returns, after its costs and funding."""
        equity = self.btc_hold.equity.to_numpy()[::DAY_BARS]
        return equity[1:] / equity[:-1] - 1

    # --- trial log ------------------------------------------------------------------------------

    def _with_slippage(self, multiple: float | None) -> BacktestConfig:
        if multiple is None:
            return self.config
        return self.config.model_copy(update={"slippage_multiplier": multiple})

    def _trial(self, strategy: str, variant: str) -> Trial:
        return Trial(
            strategy, variant, Filter.NONE.value, self.info.rules, self.info.settings
        )

    def _details(self, purpose: str, **extra: Any) -> dict[str, Any]:
        return {"purpose": purpose, **self.info.details, **extra}

    def _test_details(
        self,
        purpose: str,
        choices: Sequence[SlowChoice] | Sequence[RotationChoice],
        config: BacktestConfig,
        options: Mapping[str, Any],
    ) -> dict[str, Any]:
        return self._details(
            purpose,
            chosen={c.fold.name: c.chosen.name if c.chosen else None for c in choices},
            slippage_multiplier=config.slippage_multiplier,
            **options,
        )
