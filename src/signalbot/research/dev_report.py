"""The development report: the results first, then all the evidence."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from signalbot.research.buyhold import HoldResult
from signalbot.research.develop import StrategyStudy
from signalbot.research.metrics import Metrics
from signalbot.research.report import StrategyResult, table
from signalbot.research.trials import TrialLog


@dataclass(frozen=True)
class ExtraResult:
    """Always-included coins, reported separately because they were chosen with hindsight."""

    strategy: str
    metrics: Metrics


# Logged so every run is on record, but these aren't variants of the rules.
NOT_VARIANTS = {"walk-forward selection", "random entries", "always-included coins"}


def rule_variants(trials: TrialLog) -> int:
    """Unique rule variants tried, including funding and OI filters."""
    return len(
        {
            tuple(sorted(entry["trial"].items()))
            for entry in trials.entries()
            if entry["event"] == "started" and entry["trial"]["variant"] not in NOT_VARIANTS
        }
    )


def summary(
    studies: Sequence[StrategyStudy], holds: Mapping[str, HoldResult], variants: int
) -> list[str]:
    passed = [study.strategy.name for study in studies if study.passed]
    lines = ["## Result", ""]
    if passed:
        lines += [
            f"**{', '.join(passed)} passed every development test.** This isn't approval for "
            "paper trading. The holdout hasn't been opened, and needs the user's approval.",
        ]
    else:
        lines += [
            "**No edge found. No strategy passed every development test, so none can be used "
            "for paper trading.** The holdout hasn't been opened, so it's still unused.",
        ]
    rows = []
    for study in studies:
        failed = [check.name for check in study.checks if not check.passed]
        rows.append(
            [
                study.strategy.name,
                "**Passed**" if study.passed else "**Rejected**",
                str(study.main.metrics.trades),
                _r(study.main.metrics.expectancy_r),
                "; ".join(failed) or "-",
            ]
        )
    return [
        *lines,
        "",
        *table(["Strategy", "Decision", "Trades", "Expectancy", "Failed tests"], rows),
        f"**{variants} rule variants** were tried, including the funding and OI filters. With "
        "that many, some can look good just by luck.",
        "",
        *_tests(studies),
        *_baselines(studies, holds),
    ]


def sections(
    studies: Sequence[StrategyStudy], extra: Sequence[ExtraResult]
) -> list[str]:
    """After each strategy's details."""
    return [
        *_costs(studies),
        *_choices(studies),
        *_comparisons(studies),
        *_extra(extra),
    ]


def _tests(studies: Sequence[StrategyStudy]) -> list[str]:
    names = [check.name for check in studies[0].checks]
    rows = []
    for index, name in enumerate(names):
        cells = []
        for study in studies:
            check = study.checks[index]
            cells.append(f"{'Pass' if check.passed else '**Fail**'}: {check.detail}")
        rows.append([name, *cells])
    return [
        "### Promotion tests",
        "",
        "Every test must pass. The holdout test comes later, if it's approved.",
        "",
        *table(["Test", *(s.strategy.name for s in studies)], rows),
    ]


def _baselines(
    studies: Sequence[StrategyStudy], holds: Mapping[str, HoldResult]
) -> list[str]:
    rows = []
    for study in studies:
        found = study.random
        if found is None:
            rows.append([study.strategy.name, "-", "-", "-", "-", "-"])
            continue
        values = np.asarray(found.expectancies)
        own = study.main.metrics.expectancy_r
        beaten = float(np.mean(values < own)) if own is not None else 0.0
        rows.append(
            [
                study.strategy.name,
                _r(own),
                _r(float(np.median(values))),
                _r(found.threshold),
                f"{100 * beaten:.1f}%",
                f"{found.unmatched} of {len(values)}",
            ]
        )
    hold_rows = [
        [
            name,
            f"{100 * hold.total_return:+.1f}%",
            f"{100 * hold.max_drawdown:.1f}%",
            f"{hold.costs:,.0f}",
            f"{hold.funding:+,.0f}",
        ]
        for name, hold in holds.items()
    ]
    strategy_rows = []
    for study in studies:
        equity = study.main.result.equity
        change = float(equity.iloc[-1] / equity.iloc[0] - 1)
        drawdown = study.main.metrics.max_drawdown
        strategy_rows.append(
            [
                study.strategy.name,
                f"{100 * change:+.1f}%",
                "-" if drawdown is None else f"{100 * drawdown:.1f}%",
                "-",
                "-",
            ]
        )
    return [
        "### Random entries",
        "",
        "Each simulation uses the same coins, folds, directions, regimes and number of trades "
        "where possible, with the same exits, costs and portfolio limits. Entry times are "
        "random. Stop distances come from the strategy's own trades. \"Different trade "
        "count\" shows how many simulations couldn't match the strategy's number of trades.",
        "",
        *table(
            ["Strategy", "Strategy", "Random median", "Random 95th percentile",
             "Random runs it beat", "Different trade count"],
            rows,
        ),
        "### Buy and hold",
        "",
        "This uses the same period, fees, slippage and funding, without leverage. Costs and "
        "funding are in dollars, starting from $10,000. Strategies only risk 0.5% per trade, "
        "so **returns aren't directly comparable**. Compare drawdowns too. Each strategy's "
        "costs are in its own tables.",
        "",
        *table(
            ["", "Total return", "Max drawdown", "Fees and slippage ($)", "Funding ($)"],
            hold_rows + strategy_rows,
        ),
    ]


def _costs(studies: Sequence[StrategyStudy]) -> list[str]:
    rows = []
    for study in studies:
        tests = [("Normal", study.main), ("Entry 15 minutes later", study.delayed)]
        tests += [(f"{multiple:g}x slippage", o) for multiple, o in study.slippage.items()]
        tests.append(("Without portfolio limits", study.unlimited))
        for name, outcome in tests:
            rows.append([study.strategy.name, name, *_result(outcome.metrics)])
    return [
        "## Cost and portfolio tests",
        "",
        "These use the same chosen variants and entry rules. Only the later-entry test is a "
        "promotion rule. Higher slippage changes fills, including exits and targets, but not "
        "whether the cost rule allows an entry. Trades can still change, because results "
        "affect position sizes and open positions. Without portfolio limits, each signal is "
        "sized from the starting equity.",
        "",
        *table(["Strategy", "Test", *RESULT_HEADERS], rows),
    ]


def _choices(studies: Sequence[StrategyStudy]) -> list[str]:
    folds = [choice.fold.name for choice in studies[0].choices]
    rows = []
    for index, name in enumerate(folds):
        cells = []
        for study in studies:
            chosen = study.choices[index].chosen
            cells.append(chosen.name if chosen else "no trades")
        rows.append([name, *cells])
    rows.append(
        ["**Final (Mar-Aug 2026)**", *(s.final_variant or "none" for s in studies)]
    )
    return [
        "## Chosen variants",
        "",
        "Each fold uses only its training period. A variant needs at least 30 training trades "
        "and a result above 0. Otherwise, the strategy doesn't trade that fold. The final row "
        "uses the last 6 months before the holdout, and wasn't used for these results.",
        "",
        *table(["Test period", *(s.strategy.name for s in studies)], rows),
    ]


def _comparisons(studies: Sequence[StrategyStudy]) -> list[str]:
    lines = [
        "## Do funding and OI filters help?",
        "",
        "**These are comparisons only, and can't be promoted.** Each filter chooses its own "
        "variants. Within each group, every filter uses the same coins, folds and starting "
        "signals. Missing data only turns off its own filter.",
        "",
        "> **OI survivorship bias:** verified OI covers only today's 21 coins. Those groups "
        "use coins that were on past lists **and** are in today's OI data, so they leave out "
        "coins that faded or were delisted. They cover only the latest folds with OI for all "
        "of their training.",
        "",
    ]
    for group in dict.fromkeys(c.group for s in studies for c in s.comparisons):
        rows = []
        for study in studies:
            for item in study.comparisons:
                if item.group == group:
                    traded = sum(choice.chosen is not None for choice in item.choices)
                    rows.append(
                        [
                            study.strategy.name,
                            item.chosen.value,
                            f"{traded} of {len(item.choices)}",
                            *_result(item.metrics),
                        ]
                    )
        lines += [
            f"### {group}",
            "",
            *table(["Strategy", "Filter", "Folds traded", *RESULT_HEADERS], rows),
        ]
    return lines


def _extra(extra: Sequence[ExtraResult]) -> list[str]:
    rows = [[item.strategy, *_result(item.metrics)] for item in extra]
    return [
        "## Always-included coins (chosen with hindsight)",
        "",
        "> **Biased:** TAO, SOL, LINK and SUI were chosen in 2026, after this period started. "
        "These results aren't used in any decision.",
        "",
        "They use our API candles and funding, and each fold's main chosen variants, for the "
        "test periods from June 2025. These four coins can trade in every month. OI filters "
        "aren't used.",
        "",
        *table(["Strategy", *RESULT_HEADERS], rows),
    ]


RESULT_HEADERS = [
    "Trades", "Per week", "Win rate", "Expectancy", "95% range", "Profit factor",
    "Max drawdown",
]  # fmt: skip


def _result(m: Metrics) -> list[str]:
    interval = "-" if m.interval is None else f"{m.interval[0]:+.2f} to {m.interval[1]:+.2f}"
    factor = "-" if m.profit_factor is None else f"{m.profit_factor:.2f}"
    if m.trades and m.profit_factor is None:
        factor = "undefined"
    return [
        f"{m.trades} (small sample)" if m.small_sample else str(m.trades),
        f"{m.trades_per_week:.2f}",
        "-" if m.win_rate is None else f"{100 * m.win_rate:.1f}%",
        _r(m.expectancy_r),
        interval,
        factor,
        "-" if m.max_drawdown is None else f"{100 * m.max_drawdown:.1f}%",
    ]


def _r(value: float | None) -> str:
    return "-" if value is None else f"{value:+.3f}R"


def strategy_results(
    studies: Sequence[StrategyStudy], markets: Mapping, config  # noqa: ANN001
) -> list[StrategyResult]:
    """For the standard per-strategy sections and charts."""
    return [
        StrategyResult(
            name=study.strategy.name,
            variant="walk-forward",
            result=study.main.result,
            markets=markets,
            config=config,
            period=study.main.period,
            folds={choice.fold.name: choice.fold.test for choice in study.choices},
        )
        for study in studies
    ]
