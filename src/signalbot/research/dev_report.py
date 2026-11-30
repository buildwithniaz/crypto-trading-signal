"""The development report: the results first, then all the evidence."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from signalbot.research.buyhold import HoldResult
from signalbot.research.develop import StrategyStudy
from signalbot.research.metrics import Metrics
from signalbot.research.report import StrategyResult, table
from signalbot.research.trials import TrialLog
from signalbot.research.walkforward import TrainScore


@dataclass(frozen=True)
class ExtraResult:
    """Always-included coins, reported separately because they were chosen with hindsight."""

    strategy: str
    metrics: Metrics


# Logged so every run is on record, but these aren't variants of the rules.
HOLD_VARIANT = "buy-and-hold baseline"
NOT_VARIANTS = {
    "walk-forward selection", "random entries", "always-included coins", HOLD_VARIANT,
}  # fmt: skip


# The wording the user approved. Don't call the holdout unused or unseen.
HOLDOUT_NOTE = (
    "No strategy backtests have been run on the holdout. Some data from those dates was "
    "used for data-quality checks and early watchlist work."
)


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
            f"paper trading. {HOLDOUT_NOTE} Opening it needs the user's approval.",
        ]
    else:
        lines += [
            "**No edge found. No strategy passed every development test, so none can be used "
            f"for paper trading.** {HOLDOUT_NOTE}",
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
        "that many, some can look good just by luck. The variant count at the top is higher, "
        "because it also counts test procedures: walk-forward selection, random entries, "
        "always-included coins and buy-and-hold. Those aren't rule variants.",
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
        "count\" shows how many simulations couldn't match the strategy's number of trades. "
        "**They're still included.** If there are many, the percentile comes partly from runs "
        "with different trade counts, so it's only an approximate comparison.",
        "",
        *table(
            ["Strategy", "Strategy expectancy", "Random median", "Random 95th percentile",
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


# --- do costs remove a raw edge? ---------------------------------------------------

# Allows for rounding in the last digits.
TOLERANCE = 1e-9


def diagnostic(studies: Sequence[StrategyStudy]) -> list[str]:
    """Results before and after costs. It never affects a choice or promotion rule."""
    differences: list[float] = []

    def check(gross: float, slippage: float, fees: float, funding: float, net: float) -> None:
        differences.append(abs(net - (gross - slippage - fees + funding)))

    tests = []
    for study in studies:
        m = study.main.metrics
        values = (m.average_gross_r, m.slippage_r, m.fees_r, m.funding_r, m.expectancy_r)
        if not m.trades or None in values:
            tests.append([study.strategy.name, "0 (no test trades)", *["-"] * 6])
            continue
        check(*values)
        tests.append(
            [
                study.strategy.name,
                f"{m.trades} (small sample)" if m.small_sample else str(m.trades),
                *_parts(*values),
                _reading(m.average_gross_r, m.expectancy_r),
            ]
        )

    averages: list[list[str]] = []
    ranges: list[list[str]] = []
    total_averages: list[list[str]] = []
    total_ranges: list[list[str]] = []
    for study in studies:
        everything: list[TrainScore] = []
        for index, variant in enumerate(study.strategy.variants):
            scores = [choice.scores[index] for choice in study.choices]
            scores.append(study.final_scores[index])
            if any(score.variant != variant.name for score in scores):
                raise ValueError("training scores must be in variant order")
            for score in scores:
                if score.breakdown and score.expectancy_r is not None:
                    b = score.breakdown
                    check(b.gross_r, b.slippage_r, b.fees_r, b.funding_r, score.expectancy_r)
            everything += scores
            _add_training([study.strategy.name, variant.name], scores, averages, ranges)
        _add_training([study.strategy.name], everything, total_averages, total_ranges)

    largest = max(differences, default=0.0)
    passed = "**Pass**" if largest <= TOLERANCE else "**FAIL**"
    average_headers = [
        "Trades in each window", "Gross R", "Slippage (R)", "Fees (R)", "Funding (R)", "Net R",
    ]  # fmt: skip
    range_headers = ["Gross R range", "Gross above 0", "Net R range", "Net above 0"]
    return [
        "## Do costs remove a raw edge?",
        "",
        "This section is only a diagnostic. **Nothing here chooses a variant or affects a "
        "promotion rule.**",
        "",
        "`net = gross - slippage - fees + funding`. Every value is the average R per trade. "
        "Negative funding means paid, and positive means received.",
        "",
        f"**Check:** {passed}. The formula was checked on all {len(differences)} test and "
        f"training results with trades. The largest difference was {largest:.1e}R.",
        "",
        "How to read it:",
        "",
        "- **This isn't a separate backtest without costs.** It only uses trades that were taken "
        "after the approved 0.2R cost rule and the position limits. Trades that were skipped "
        "because of costs aren't included.",
        "- **Costs still affect gross R.** Targets depend on the actual entry price, which "
        "includes slippage. So changing costs can change when a trade exits.",
        "- **A positive gross result isn't an edge that can be traded.** With this many "
        "variants, some will look good by luck. Only the net result counts.",
        "",
        "### Test trades",
        "",
        "These are the main walk-forward results. The costs are averages per trade.",
        "",
        *table(
            ["Strategy", "Trades", "Gross R", "Slippage (R)", "Fees (R)", "Funding (R)",
             "Net R", "Before and after costs"],
            tests,
        ),
        "### Training trades",
        "",
        "> **These are training results, not evidence of an edge.** They only give strategies "
        "without test trades something to show. Windows overlap and variants can share trades, "
        "so the same trade can be counted many times. Trades are never added up across windows, "
        "and there are no 95% ranges.",
        "",
        "Each variant has 13 training windows: one for each of the 12 test periods, and one for "
        "the final choice. Each value is the average of its windows' results, so every window "
        "counts equally, however many trades it has. Windows without trades are left out, and "
        "the number of windows shows this. Funding and OI filters aren't used. The trial log "
        "has every window's values.",
        "",
        "**Summary for each strategy,** across every variant and window. Each variant in a "
        "window counts as one result:",
        "",
        *table(["Strategy", "Results with trades", *average_headers], total_averages),
        *table(["Strategy", *range_headers], total_ranges),
        "**Each variant:**",
        "",
        *table(["Strategy", "Variant", "Windows with trades", *average_headers], averages),
        *table(["Strategy", "Variant", *range_headers], ranges),
    ]  # fmt: skip


def _parts(
    gross: float, slippage: float, fees: float, funding: float, net: float
) -> list[str]:
    return [_r(gross), f"{slippage:.3f}", f"{fees:.3f}", f"{funding:+.3f}", _r(net)]


def _reading(gross: float, net: float) -> str:
    if gross <= 0:
        return "Not above 0 even before costs"
    return "Above 0 before costs only" if net <= 0 else "Above 0 before and after costs"


def _add_training(
    label: list[str],
    scores: Sequence[TrainScore],
    averages: list[list[str]],
    ranges: list[list[str]],
) -> None:
    found = [(s.breakdown, s.expectancy_r) for s in scores if s.breakdown]
    if not found:
        averages.append([*label, f"0 of {len(scores)}", *["-"] * 6])
        ranges.append([*label, *["-"] * 4])
        return
    gross = [b.gross_r for b, _ in found]
    net = [value for _, value in found]
    counts = [s.trades for s in scores]
    means = [
        float(np.mean(values))
        for values in (
            gross, [b.slippage_r for b, _ in found], [b.fees_r for b, _ in found],
            [b.funding_r for b, _ in found], net,
        )
    ]  # fmt: skip
    averages.append(
        [
            *label,
            f"{len(found)} of {len(scores)}",
            f"{min(counts)} to {max(counts)}",
            *_parts(*means),
        ]
    )
    ranges.append(
        [
            *label,
            f"{min(gross):+.3f} to {max(gross):+.3f}",
            f"{sum(value > 0 for value in gross)} of {len(found)}",
            f"{min(net):+.3f} to {max(net):+.3f}",
            f"{sum(value > 0 for value in net)} of {len(found)}",
        ]
    )


# --- checks on single fills ----------------------------------------------------------

WORST_TRADES = 5


def fill_checks(studies: Sequence[StrategyStudy]) -> list[str]:
    """The worst fills, so a slippage bug can't hide in the averages."""
    rows = []
    worst = []
    for study in studies:
        name = study.strategy.name
        tests = [("Normal", study.main), ("Entry 15 minutes later", study.delayed)]
        tests += [(f"{multiple:g}x slippage", o) for multiple, o in study.slippage.items()]
        tests.append(("Without portfolio limits", study.unlimited))
        for test, outcome in tests:
            trades = outcome.result.trades
            if not trades:
                rows.append([name, test, "-", "-", "-"])
                continue
            highest = max(trade.highest_slippage for trade in trades)
            lowest = min(trade.r for trade in trades)
            drop = -float(outcome.result.equity.diff().min())
            rows.append([name, test, _share(highest), _r(lowest), f"{drop:,.0f}"])
        training = [
            score.breakdown.highest_slippage
            for scores in (*(choice.scores for choice in study.choices), study.final_scores)
            for score in scores
            if score.breakdown
        ]
        rows.append([name, "Training", _share(max(training)) if training else "-", "-", "-"])
        if study.random:
            rows.append(
                [name, "Random entries", _share(study.random.highest_slippage), "-", "-"]
            )
        trades = study.main.result.trades
        chosen = {
            id(trade): trade
            for order in (lambda t: t.r, lambda t: -t.highest_slippage)
            for trade in sorted(trades, key=order)[:WORST_TRADES]
        }
        for trade in sorted(chosen.values(), key=lambda t: t.r):
            worst.append(
                [
                    name,
                    trade.entry.symbol,
                    "long" if trade.entry.direction > 0 else "short",
                    f"{trade.entry_time:%Y-%m-%d %H:%M}",
                    f"{trade.exit_time:%Y-%m-%d %H:%M}",
                    trade.exit_reason,
                    _r(trade.gross_r),
                    f"{trade.slippage / trade.entry.risk:.3f}",
                    _r(trade.r),
                    _share(trade.highest_slippage),
                ]
            )
    return [
        "## Fill checks",
        "",
        "These would show another slippage bug. The limit is 50%, which should be used only if "
        "conditions have never been known. 2x and 3x slippage tests are higher on purpose. "
        "Slippage is a share of price, for the worse of a trade's two fills. Random entries "
        "use each simulation's final trades. The equity drop is the largest over a single "
        "candle, in dollars, starting from $10,000. The trial log has the highest slippage for "
        "filter comparisons and always-included coins.",
        "",
        *table(
            ["Strategy", "Test", "Highest slippage", "Largest loss", "Largest equity drop ($)"],
            rows,
        ),
        f"**Main test trades to check:** each strategy's {WORST_TRADES} lowest results and "
        f"{WORST_TRADES} highest fill slippages. Some trades are in both groups. Times are UTC.",
        "",
        *(
            table(
                ["Strategy", "Coin", "Direction", "Entry", "Exit", "Exit reason", "Gross R",
                 "Slippage (R)", "Net R", "Highest slippage"],
                worst,
            )
            if worst
            else ["None.", ""]
        ),
    ]  # fmt: skip


def _share(value: float) -> str:
    return f"{100 * value:.2f}%"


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
