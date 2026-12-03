"""Round 2's report sections. H1 and H3 also get the standard sections and charts.

Without H1 and H3, nothing is shown for them except why they weren't run.
"""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from signalbot.regime.classifier import Regime
from signalbot.research.buyhold import HoldResult
from signalbot.research.charts import equity_chart
from signalbot.research.dataset import Dataset
from signalbot.research.dev_report import HOLDOUT_NOTE
from signalbot.research.metrics import max_drawdown
from signalbot.research.promotion import Check
from signalbot.research.report import table
from signalbot.research.resampling import DAYS_PER_YEAR, sharpe
from signalbot.research.rotation_study import RotationTest, average_parts
from signalbot.research.round2 import PortfolioStudy, TradeStudy

Study = TradeStudy | PortfolioStudy
WORST_TRADES = 3


NOT_RUN = (
    "**H1 and H3 weren't run on real data, so this says nothing about whether they work.** "
    "None of their signals were calculated. They share a random test. On made-up data without "
    "an edge, H3 reached its stop limit for trades that happen together, and H1 was 1 below it. "
    "Both wait for a new comparison that has to pass calibration first. **The pass limits still "
    "allow for four strategies,** so running only two didn't make them easier.",
)

H2_EARLIER = (
    "**H2a and H2b aren't in this run.** They had their one approved run earlier, under the "
    "H2-only note, and both were rejected. Their report is "
    "[phase-2-round-2-report.md](phase-2-round-2-report.md). They don't run again. **The pass "
    "limits still allow for four strategies.** H1 and H3 use the grouped random comparison, "
    "which passed its calibration on made-up data before this run.",
)

# The grouped calibration, from logs/calibration-round2-grouped.txt (code f5757f6, run
# from 4206d10): passes for the random test, bootstrap and both, out of 400 made-up
# markets per case, or 800 combined. All were run once, before any H1/H3 real data.
CALIBRATION = (
    ("H1 separate", 4, 20, 4), ("H1 clustered", 1, 16, 1), ("H1 nearby", 1, 17, 1),
    ("H1 waves", 5, 24, 5), ("H3 separate", 4, 15, 4), ("H3 clustered", 4, 16, 4),
    ("H3 nearby", 2, 16, 2), ("H3 waves", 8, 26, 8),
)  # fmt: skip
CALIBRATION_COMBINED = (
    ("Separate", 8, 35, 8), ("Clustered", 5, 32, 5), ("Nearby", 3, 33, 3),
    ("Waves", 13, 50, 13),
)  # fmt: skip
WAVES_NOTE = (
    "**On made-up data without an edge, the waves cases were 1 below their limits:** H1 and "
    "H3 combined had 13 of 800 passes for both tests (stop at 14) and 50 bootstrap passes "
    "(stop at 51), and H3 alone had 8 of 400 (stop at 9). They passed under the limits set "
    "before the calibration, so nothing was changed. **If signals come in waves, the "
    "random test may pass by luck more often than 1%, so a pass here needs the holdout or "
    "paper trading before it means anything.**"
)


def calibration_section() -> list[str]:
    """All eight grouped calibration cases, and H1 and H3 combined."""
    rows = [[case, str(a), str(b), str(c)] for case, a, b, c in CALIBRATION]
    combined = [[kind, str(a), str(b), str(c)] for kind, a, b, c in CALIBRATION_COMBINED]
    return [
        "## Calibration of the random tests on made-up data",
        "",
        "Before H1 and H3 ran on real data, their tests ran on made-up markets without an "
        "edge: 400 for each case, with signals that are separate, clustered (2-3 coins at "
        "once), nearby (delayed by up to 20 hours) or in waves (three clusters 24-72 hours "
        "apart). Each number is how many markets passed, so luck alone. Limits: 9 for the "
        "random test and for both, and 28 for the bootstrap, or 14, 51 and 14 for H1 and H3 "
        "combined. **No limit was reached.** The first calibration, before trades were "
        "grouped, stopped at H3 clustered with 9 passes for both, and H1 clustered had 8.",
        "",
        *table(["Case", "Random test", "Bootstrap", "Both"], rows),
        *table(["H1 + H3 combined", "Random test", "Bootstrap", "Both"], combined),
        f"> {WAVES_NOTE}",
        "",
        "Made-up markets have one regime and always-allowed coins, and each case used one fixed "
        "variant. So regime matching, coin-list changes and choosing variants weren't tested.",
        "",
    ]


# --- the result -----------------------------------------------------------------------------


def summary(
    trades: Sequence[TradeStudy],
    portfolios: Sequence[PortfolioStudy],
    holds: Mapping[str, HoldResult],
    btc_sharpe: float | None,
    before: int,
    after: int,
) -> list[str]:
    studies: list[Study] = [*trades, *portfolios]
    passed = [study.name for study in studies if study.passed]
    if passed:
        lines = [
            f"**{', '.join(passed)} passed every development test.** This isn't proof of an "
            "edge, and isn't approval for the holdout, paper trading or real money. "
            f"{HOLDOUT_NOTE} Opening it needs the user's approval. If the holdout can't confirm "
            "a strategy, it can use paper trading instead, but **only after the user approves "
            "a separate plan with its pass rules.** There are no real-money signals until "
            "paper trading passes.",
        ]
    else:
        lines = [
            "**No edge found. No strategy "
            + ("" if trades else "that was run ")
            + "passed every development test, so none can use the "
            f"holdout or paper trading.** {HOLDOUT_NOTE}",
        ]
    if not trades:
        lines += ["", *NOT_RUN]
    if not portfolios:
        lines += ["", *H2_EARLIER]
    if trades:
        lines += ["", f"> {WAVES_NOTE}"]
    rows = []
    for study in studies:
        failed = [check.name for check in study.checks if not check.passed]
        rows.append(
            [
                study.name,
                "**Passed**" if study.passed else "**Rejected**",
                f"{sum(c.chosen is not None for c in study.choices)} of {len(study.choices)}",
                _main_result(study),
                str(len(failed)),
            ]
        )
    return [
        "## Result",
        "",
        *lines,
        "",
        *table(
            ["Strategy", "Decision", "Folds traded", "Result after costs", "Failed tests"], rows
        ),
        f"**Rule variants: {before} before round 2, and {after} now.** With that many, some can "
        "look good just by luck, and these tests don't fully correct for it. **These dates "
        "aren't fresh:** round 1 used them, and round 2's ideas came after seeing its results.",
        "",
        "Only training results choose a variant. If none qualifies, that fold isn't traded and "
        "counts as not positive. Variants that weren't chosen never run on test periods.",
        "",
        *_checks("H1 and H3: pass rules", trades),
        *_checks("H2a and H2b: pass rules", portfolios),
        *_baselines(studies, holds, btc_sharpe),
    ]


def _main_result(study: Study) -> str:
    if isinstance(study, TradeStudy):
        metrics = study.main.metrics
        return f"{metrics.trades} trades, {_r(metrics.expectancy_r)} each"
    found = study.results
    return f"{_percent(found.total_return, 1)} total, Sharpe {_plain(found.sharpe)}"


def _checks(title: str, studies: Sequence[Study]) -> list[str]:
    if not studies:
        return []
    names = [check.name for check in studies[0].checks]
    if any([check.name for check in study.checks] != names for study in studies):
        raise ValueError("strategies in one table need the same rules")

    def cell(check: Check) -> str:
        return f"{'Pass' if check.passed else '**Fail**'}: {check.detail}"

    rows = [
        [name, *(cell(study.checks[index]) for study in studies)]
        for index, name in enumerate(names)
    ]
    return [
        f"### {title}",
        "",
        "Every rule must pass.",
        "",
        *table(["Rule", *(study.name for study in studies)], rows),
    ]


def _baselines(
    studies: Sequence[Study], holds: Mapping[str, HoldResult], btc_sharpe: float | None
) -> list[str]:
    risk = (
        " H1 and H3 risk only 0.5% per trade, so **their total returns can't be compared "
        "directly**."
        if any(isinstance(study, TradeStudy) for study in studies)
        else ""
    )
    rows = []
    for name, hold in holds.items():
        shown = _plain(btc_sharpe) if name == "BTC" else _plain(_hold_sharpe(hold))
        rows.append(
            [name, _percent(hold.total_return, 1), _share(hold.max_drawdown), shown,
             f"{hold.costs:,.0f}", f"{hold.funding:+,.0f}"]
        )  # fmt: skip
    for study in studies:
        if isinstance(study, PortfolioStudy):
            equity, returns = study.main.equity, study.main.daily.returns
        else:
            equity = study.main.result.equity
            values = equity.to_numpy()[::96]
            returns = values[1:] / values[:-1] - 1
        rows.append(
            [study.name, _percent(float(equity.iloc[-1] / equity.iloc[0] - 1), 1),
             _share(max_drawdown(equity)), _plain(sharpe(returns)), "-", "-"]
        )  # fmt: skip
    return [
        "### Compared with buy and hold",
        "",
        "The same period, fees, slippage and funding. The baselines were run again and match "
        "the corrected round 1 results exactly. Costs and funding are in dollars, starting "
        f"from $10,000.{risk} The strategies' own costs are below.",
        "",
        *table(
            ["", "Total return", "Max drawdown", "Sharpe ratio", "Fees and slippage ($)",
             "Funding ($)"],
            rows,
        ),
    ]  # fmt: skip


def _hold_sharpe(hold: HoldResult) -> float | None:
    values = hold.equity.to_numpy()[::96]
    return sharpe(values[1:] / values[:-1] - 1)


# --- H1 and H3 ----------------------------------------------------------------------------------


def trade_summary(studies: Sequence[TradeStudy]) -> list[str]:
    """Gross, costs and net for tests and training, random entries and extra tests."""
    if not studies:
        return []
    rows = []
    for study in studies:
        m = study.main.metrics
        rows.append(
            [study.name, str(m.trades), f"{m.trades_per_week:.2f}", _r(m.average_gross_r),
             _cost(m.slippage_r), _cost(m.fees_r), _signed(m.funding_r), _r(m.expectancy_r)]
        )  # fmt: skip
    total = sum(study.main.metrics.trades for study in studies)
    weeks = studies[0].main.period.weeks
    rows.append(
        ["**Both**", f"**{total}**", f"**{total / weeks:.2f}**", "-", "-", "-", "-", "-"]
    )
    worst = max((abs(_gap(study)) for study in studies), default=0.0)
    return [
        "## H1 and H3: before costs, costs and after costs",
        "",
        "Average R per trade: `net = gross - slippage - fees + funding`. **This check "
        f"{'passes' if worst < 1e-9 else 'FAILS'}:** the largest difference is {worst:.1e}R. "
        "Negative funding means paid. Weeks without trades count too. Each strategy has its "
        "own portfolio, so running both in one would give fewer trades than the total.",
        "",
        *table(
            ["Strategy", "Trades", "Per week", "Gross", "Slippage", "Fees", "Funding", "Net"],
            rows,
        ),
        *_trade_training(studies),
        *_matched(studies),
        *_trade_tests(studies),
        *_trade_concentration(studies),
        *_trade_fills(studies),
    ]


def _gap(study: TradeStudy) -> float:
    m = study.main.metrics
    parts = (m.expectancy_r, m.average_gross_r, m.slippage_r, m.fees_r, m.funding_r)
    if None in parts:
        return 0.0
    net, gross, slippage, fees, funding = (float(part) for part in parts if part is not None)
    return net - (gross - slippage - fees + funding)


TRAINING_WARNING = (
    "> **These are training results, not evidence of an edge.** Windows overlap, variants "
    "share trades and positions, and the best variant is chosen from these results. Each "
    "value is the average of 13 windows: one for each test period, and one for the final "
    "choice. The trial log has every window."
)


def _trade_training(studies: Sequence[TradeStudy]) -> list[str]:
    rows = []
    for study in studies:
        windows = [*(choice.scores for choice in study.choices), study.final_scores]
        for index, variant in enumerate(study.strategy.variants):
            scores = [scores[index] for scores in windows]
            found = [score.breakdown for score in scores if score.breakdown]
            net = [s.expectancy_r for s in scores if s.expectancy_r is not None]

            def mean(name: str) -> float | None:
                values = [getattr(part, name) for part in found]  # noqa: B023
                return float(np.mean(values)) if values else None

            rows.append(
                [study.name, variant.name,
                 f"{min(s.trades for s in scores)} to {max(s.trades for s in scores)}",
                 _r(mean("gross_r")), _cost(mean("slippage_r")), _cost(mean("fees_r")),
                 _signed(mean("funding_r")), _r(float(np.mean(net)) if net else None),
                 f"{sum(value > 0 for value in net)} of {len(scores)}"]
            )  # fmt: skip
    return [
        "### H1 and H3: training results for every variant",
        "",
        TRAINING_WARNING,
        "",
        *table(
            ["Strategy", "Variant", "Trades in each window", "Gross", "Slippage", "Fees",
             "Funding", "Net", "Windows above 0"],
            rows,
        ),
        "If H1's idea is right, 5% should usually do better than 10% before costs. This isn't "
        "a pass rule.",
        "",
    ]  # fmt: skip


def _matched(studies: Sequence[TradeStudy]) -> list[str]:
    rows: list[list[str]] = []
    groups: list[list[str]] = []
    for study in studies:
        found = study.random
        if found is None:
            rows.append([study.name, *["-"] * 5])
            groups.append([study.name, *["-"] * 7])
            continue
        median = float(np.median(found.expectancies)) if found.expectancies else None
        top = float(np.percentile(found.expectancies, 99)) if found.expectancies else None
        rows.append(
            [study.name, _r(study.main.metrics.expectancy_r), _r(median), _r(top),
             "none" if found.p is None else f"{found.p:.4f}", _r(found.lower_excess)]
        )  # fmt: skip
        groups.append(
            [study.name, str(found.groups), f"{found.average_group:.2f}",
             str(found.largest_group), str(found.grouped_trades), str(found.fewest_shifts),
             str(found.any_regime), str(found.unmatched)]
        )  # fmt: skip
    failed = [
        study.name for study in studies if study.random is not None and study.random.unmatched
    ]
    return [
        "### H1 and H3: random entries",
        "",
        "Trades whose signals are less than 24 hours after a group's first signal, in the same "
        "fold, form a group. **Every trade in a group moves by the same amount of time**, in "
        "4h steps, so trades that happen together stay together. Each random trade has the "
        "same coin, fold, direction, regime, size, stop distance and exits as its real trade. "
        "**Every simulation has exactly the same number of trades.** If fewer than 30 shifts "
        "were possible, any allowed regime was used for the whole group. If there were still "
        "too few, the group is unmatched and the strategy fails both tests. The excess is "
        "each trade's R minus the average of its random trades.",
        "",
        *table(
            ["Strategy", "Strategy", "Random median", "Random 99th percentile", "p",
             "Excess: 5th bootstrap percentile"],
            rows,
        ),
        *table(
            ["Strategy", "Groups", "Trades per group", "Largest group",
             "Trades in groups of two or more", "Fewest possible shifts",
             "Groups that needed any regime", "Unmatched groups"],
            groups,
        ),
        *(
            [f"**{' and '.join(failed)} failed both random tests because at least one group "
             "had fewer than 30 possible shifts, even with any allowed regime.** This isn't "
             "evidence about the strategy itself.", ""]
            if failed
            else []
        ),
    ]  # fmt: skip


def _trade_tests(studies: Sequence[TradeStudy]) -> list[str]:
    rows = []
    for study in studies:
        tests = [("Normal", study.main), ("Entry 15 minutes later", study.delayed)]
        tests += [(f"{m:g}x slippage", found) for m, found in study.slippage.items()]
        tests.append(("Without portfolio limits", study.unlimited))
        for name, outcome in tests:
            m = outcome.metrics
            rows.append(
                [study.name, name, str(m.trades), f"{m.trades_per_week:.2f}",
                 _r(m.expectancy_r), _plain(m.profit_factor), _share(m.max_drawdown)]
            )  # fmt: skip
    return [
        "### H1 and H3: delay, slippage and portfolio tests",
        "",
        "Entry 15 minutes later and 2x slippage are pass rules. The others are only shown. "
        "Higher slippage changes fills, but not whether the cost limit allows an entry.",
        "",
        *table(
            ["Strategy", "Test", "Trades", "Per week", "Expectancy", "Profit factor",
             "Max drawdown"],
            rows,
        ),
    ]  # fmt: skip


def _trade_concentration(studies: Sequence[TradeStudy]) -> list[str]:
    rows = []
    for study in studies:
        totals: Counter[str] = Counter()
        for trade in study.main.result.trades:
            totals[trade.entry.symbol] += trade.r  # type: ignore[assignment]
        everything = sum(totals.values())
        for name, value in sorted(totals.items(), key=lambda i: (-abs(i[1]), i[0]))[:5]:
            rows.append([study.name, name, f"{value:+.2f}R", f"{everything:+.2f}R"])
    return [
        "### H1 and H3: the coins that mattered most",
        "",
        "Total net R, up or down. Every coin is in the detailed tables below.",
        "",
        *(
            table(["Strategy", "Coin", "Coin's total", "Strategy's total"], rows)
            if rows
            else ["No trades.", ""]
        ),
    ]


def _trade_fills(studies: Sequence[TradeStudy]) -> list[str]:
    rows = []
    worst = []
    for study in studies:
        tests = [("Normal", study.main), ("Entry 15 minutes later", study.delayed)]
        tests += [(f"{m:g}x slippage", found) for m, found in study.slippage.items()]
        tests.append(("Without portfolio limits", study.unlimited))
        for name, outcome in tests:
            trades = outcome.result.trades
            if trades:
                highest = max(trade.highest_slippage for trade in trades)
                drop = -float(outcome.result.equity.diff().min())
                lowest = min(trade.r for trade in trades)
                rows.append([study.name, name, _share(highest, 2), _r(lowest), f"{drop:,.0f}"])
        training = [
            score.breakdown.highest_slippage
            for scores in (*(choice.scores for choice in study.choices), study.final_scores)
            for score in scores
            if score.breakdown
        ]
        if training:
            rows.append([study.name, "Training", _share(max(training), 2), "-", "-"])
        if study.random:
            rows.append(
                [study.name, "Random entries", _share(study.random.highest_slippage, 2),
                 "-", "-"]
            )  # fmt: skip
        for trade in sorted(study.main.result.trades, key=lambda t: t.r)[:WORST_TRADES]:
            worst.append(
                [study.name, trade.entry.symbol,
                 "long" if trade.entry.direction > 0 else "short",
                 f"{trade.entry_time:%Y-%m-%d %H:%M}", f"{trade.exit_time:%Y-%m-%d %H:%M}",
                 trade.exit_reason, _r(trade.gross_r), _r(trade.r),
                 _share(trade.highest_slippage, 2)]
            )  # fmt: skip
    return [
        "### H1 and H3: the worst fills and trades",
        "",
        "Averages can hide a bad fill, so this shows the extremes. 50% is the safety limit "
        "for slippage. The equity drop is the largest in one 15m candle.",
        "",
        *table(
            ["Strategy", "Test", "Highest slippage in one fill", "Worst trade",
             "Largest equity drop ($)"],
            rows,
        ),
        *(
            table(
                ["Strategy", "Coin", "Direction", "Entered", "Closed", "Reason", "Gross",
                 "Net", "Highest slippage"],
                worst,
            )
            if worst
            else []
        ),
    ]  # fmt: skip


# --- H2a and H2b -----------------------------------------------------------------------------------


def portfolio_sections(
    studies: Sequence[PortfolioStudy], data: Dataset, btc: str, charts: Path
) -> list[str]:
    if not studies:
        return []
    lines = [
        *_portfolio_costs(studies),
        *_portfolio_training(studies),
        *_portfolio_random(studies),
        *_portfolio_tests(studies),
    ]
    for study in studies:
        image = charts / f"{study.name.lower()}-walk-forward.png"
        equity_chart(study.main.equity, f"{study.name}, walk-forward", image)
        lines += [
            f"## {study.name}, walk-forward",
            "",
            f"![Equity and drawdown for {study.name}]({charts.name}/{image.name})",
            "",
            *_portfolio_folds(study),
            *_portfolio_groups(study, data, btc),
            *_portfolio_coins(study),
            *_portfolio_notes(study),
        ]
    return lines


def _year(parts: Mapping[str, float], name: str) -> str:
    return _percent(parts[name] * DAYS_PER_YEAR, 2)


def _portfolio_costs(studies: Sequence[PortfolioStudy]) -> list[str]:
    rows = []
    for study in studies:
        parts = average_parts(study.main.daily)
        runs = study.main.results()
        days = len(study.main.daily.net)
        weeks = days / 7
        rows.append(
            [study.name, *(_year(parts, n) for n in ("gross", "slippage", "fees", "funding", "net")),
             f"{sum(r.turnover for r in runs) / days * DAYS_PER_YEAR:.1f}x",
             f"{sum(r.rebalances for r in runs) / weeks:.2f}",
             f"{sum(r.orders for r in runs) / weeks:.2f}"]
        )  # fmt: skip
    return [
        "## H2a and H2b: before costs, costs and after costs",
        "",
        "The average daily share of equity x 365, without compounding: `net = gross - "
        "slippage - fees + funding`. Negative funding means paid. Slippage and fees are "
        "costs, so higher is worse. Every day counts, including days without positions. "
        "Turnover is the total value of all orders / equity. Orders aren't trades: each one "
        "opens, changes or closes a position. They include the extra closes and openings "
        "between folds.",
        "",
        *table(
            ["Strategy", "Gross", "Slippage", "Fees", "Funding", "Net", "Turnover each year",
             "Rebalances per week", "Orders per week"],
            rows,
        ),
    ]  # fmt: skip


def _portfolio_training(studies: Sequence[PortfolioStudy]) -> list[str]:
    rows = []
    for study in studies:
        windows = [*(choice.scores for choice in study.choices), study.final_scores]
        for index, variant in enumerate(study.strategy.variants):
            scores = [scores[index] for scores in windows]
            known = [score.sharpe for score in scores if score.sharpe is not None]
            parts = {
                name: float(np.mean([score.parts[name] for score in scores]))
                for name in ("gross", "slippage", "fees", "funding", "net")
            }
            rows.append(
                [study.name, variant.name,
                 f"{min(s.active_days for s in scores)} to {max(s.active_days for s in scores)}",
                 *(_year(parts, name) for name in parts),
                 _plain(float(np.mean(known)) if known else None),
                 f"{sum(value > 0 for value in known)} of {len(scores)}"]
            )  # fmt: skip
    return [
        "### H2a and H2b: training results for every variant",
        "",
        TRAINING_WARNING,
        "",
        *table(
            ["Strategy", "Variant", "Days with positions", "Gross", "Slippage", "Fees",
             "Funding", "Net", "Average Sharpe", "Windows above 0"],
            rows,
        ),
    ]  # fmt: skip


def _portfolio_random(studies: Sequence[PortfolioStudy]) -> list[str]:
    rows = []
    for study in studies:
        found = study.random
        if found is None:
            rows.append([study.name, *["-"] * 8])
            continue
        rows.append(
            [study.name, _plain(study.results.sharpe), _plain(float(np.median(found.sharpe))),
             _plain(float(np.percentile(found.sharpe, 99))), f"{found.p:.4f}",
             _plain(sharpe(study.main.daily.before_costs)),
             _plain(float(np.percentile(found.before_costs, 99))), f"{found.p_before_costs:.4f}",
             f"{found.missing_kept:.2f}"]
        )  # fmt: skip
    return [
        "### H2a and H2b: random coins",
        "",
        "Sharpe ratios. Each simulation has the same rebalances, number of positions, sizes "
        "and costs, with random coins that passed every rule except those about the score. "
        "Each side keeps as many old coins as the strategy did, if they're still allowed. "
        "The last column is the average number of those that couldn't be kept in each "
        'simulation. "Before costs" means before fees and slippage, but after funding.',
        "",
        *table(
            ["Strategy", "After costs", "Random median", "Random 99th percentile", "p",
             "Before costs", "Random 99th percentile, before costs", "p, before costs",
             "Couldn't be kept"],
            rows,
        ),
    ]  # fmt: skip


def _portfolio_tests(studies: Sequence[PortfolioStudy]) -> list[str]:
    rows = []
    for study in studies:
        tests = [("Normal", study.main), ("Orders 15 minutes later", study.delayed)]
        tests += [(f"{m:g}x slippage", found) for m, found in study.slippage.items()]
        for name, found in tests:
            runs = found.results()
            rows.append(
                [study.name, name, _percent(found.total_return, 1),
                 _plain(sharpe(found.daily.returns)), _share(max_drawdown(found.equity)),
                 f"{max((r.highest_exposure for r in runs), default=0.0):.3f}x",
                 f"{min((r.lowest_cash for r in runs), default=0.0):,.2f}",
                 _share(max((r.highest_slippage for r in runs), default=None), 2),
                 "**Yes**" if found.ruined else "No"]
            )  # fmt: skip
    return [
        "### H2a and H2b: delay, slippage, leverage and the worst fills",
        "",
        "Orders 15 minutes later and 2x slippage are pass rules. Exposure is the total value "
        "of all positions / equity. H2a sells coins to pay any negative balance. If nothing "
        "can trade, it can go above 1x until something does. H2b's shorts can make its exposure "
        "go above 1x, and the backtest doesn't model exchange liquidations.",
        "",
        *table(
            ["Strategy", "Test", "Total return", "Sharpe", "Max drawdown", "Highest exposure",
             "Lowest cash ($)", "Highest slippage in one fill", "Lost everything"],
            rows,
        ),
    ]  # fmt: skip


def _portfolio_folds(study: PortfolioStudy) -> list[str]:
    rows = []
    for run, found in zip(study.main.folds, study.results.folds, strict=True):
        rows.append(
            [run.fold.name, run.variant.name if run.variant else "not traded",
             str(found.active_days), _percent(found.total_return, 2)]
        )  # fmt: skip
    return [
        "### Walk-forward fold",
        "",
        "Each fold starts and ends with no positions.",
        "",
        *table(["Fold", "Variant", "Days with positions", "Return after costs"], rows),
    ]


def _portfolio_groups(study: PortfolioStudy, data: Dataset, btc: str) -> list[str]:
    """Years, BTC regimes, and longs and shorts."""
    daily = study.main.daily
    returns = daily.returns
    days = study.main.equity.index[:-1:96]
    rows = []
    for year in sorted(set(days.year)):
        chosen = np.asarray(days.year == year)
        growth = float(np.prod(1 + returns[chosen]) - 1)
        rows.append([str(year), str(int(chosen.sum())), str(int(daily.active[chosen].sum())),
                     _percent(growth, 2), _plain(sharpe(returns[chosen]))])  # fmt: skip
    regime = data.coins[btc].regime[data.times.get_indexer(days)]
    by_regime = []
    for item in Regime:
        chosen = regime == int(item)
        if chosen.any():
            by_regime.append(
                [item.name, str(int(chosen.sum())), str(int(daily.active[chosen].sum())),
                 _percent(float(returns[chosen].sum()), 2)]
            )  # fmt: skip
    longs, shorts = side_totals(study.main)
    return [
        "### Year",
        "",
        *table(["Year", "Days", "Days with positions", "Return", "Sharpe"], rows),
        "### BTC's regime at the start of each day",
        "",
        "Daily returns added together, without compounding. BTC's regime didn't choose these "
        "days, except through the approved rules.",
        "",
        *table(["Regime", "Days", "Days with positions", "Total of daily returns"], by_regime),
        "### Longs and shorts",
        "",
        "Net profit, as a share of each day's starting equity and then added together. Each "
        "day counts for the side chosen at the latest rebalance. A coin that's being closed "
        "counts for its earlier side. This is approximate on days when a coin changes sides, "
        "and for delayed closes.",
        "",
        *table(
            ["Side", "Total"],
            [["Longs", _percent(longs, 2)], ["Shorts", _percent(shorts, 2)]],
        ),
    ]


def side_totals(test: RotationTest) -> tuple[float, float]:
    """Each side's total net profit, as a share of each day's starting equity."""
    totals = {1: 0.0, -1: 0.0}
    for run in test.folds:
        count = (run.fold.test.end - run.fold.test.start) // pd.Timedelta(days=1)
        if run.result is not None and run.decisions:
            start = run.decisions[0].row
            changes = {(d.row - start) // 96: d.weights for d in run.decisions}
            shares = {n: run.result.daily.share(v) for n, v in run.result.daily.coins.items()}
            sides: dict[str, int] = {}
            for day in range(count):
                for name, weight in changes.get(day, {}).items():
                    sides[name] = int(math.copysign(1, weight))
                for name, values in shares.items():
                    if values[day]:
                        totals[sides[name]] += float(values[day])
    return totals[1], totals[-1]


def _portfolio_coins(study: PortfolioStudy) -> list[str]:
    daily = study.main.daily
    totals = {name: float(daily.share(v).sum()) for name, v in daily.coins.items()}
    totals = {name: value for name, value in totals.items() if value}
    everything = sum(totals.values())
    rows = [
        [name, _percent(value, 2)]
        for name, value in sorted(totals.items(), key=lambda item: -item[1])
    ]
    return [
        "### Coin",
        "",
        "Net profit, as a share of each day's starting equity and then added together. All "
        f"coins together: **{_percent(everything, 2)}**.",
        "",
        *(table(["Coin", "Total"], rows) if rows else ["No positions.", ""]),
    ]


def _portfolio_notes(study: PortfolioStudy) -> list[str]:
    skipped: Counter[str] = Counter()
    flags: Counter[str] = Counter()
    for run in study.main.results():
        skipped.update(run.skipped)
        flags.update(run.flags)
    empty = sum(not d.weights for run in study.main.folds for d in run.decisions)
    lines = ["### Skipped orders and things to check", ""]
    lines += [f"Rebalances that chose no coins: {empty}.", ""]
    rows = [["Skipped order", name, str(count)] for name, count in skipped.most_common()]
    rows += [["Flag", name, str(count)] for name, count in flags.most_common()]
    return lines + (table(["Type", "Reason", "Count"], rows) if rows else ["None.", ""])


# --- everything ------------------------------------------------------------------------------------


def choices_section(studies: Sequence[Study]) -> list[str]:
    folds = [choice.fold.name for choice in studies[0].choices]
    trades = (
        "H1 needs at least 30 trades and H3 needs at least 20, both with an average above 0. "
        if any(isinstance(study, TradeStudy) for study in studies)
        else ""
    )
    portfolios = (
        "H2a and H2b need at least 60 days with positions and a Sharpe ratio above 0. "
        if any(isinstance(study, PortfolioStudy) for study in studies)
        else ""
    )
    rows = []
    for index, name in enumerate(folds):
        chosen = [study.choices[index].chosen for study in studies]
        rows.append([name, *(variant.name if variant else "not traded" for variant in chosen)])
    rows.append(["**Final (Mar-Aug 2026)**", *(s.final_variant or "none" for s in studies)])
    return [
        "## Chosen variants",
        "",
        f"To qualify in training, {trades}{portfolios}**The final row wasn't used for any "
        "of these test results.**",
        "",
        *table(["Test period", *(study.name for study in studies)], rows),
    ]


def _r(value: float | None) -> str:
    return "-" if value is None else f"{value:+.3f}R"


def _cost(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}R"


def _signed(value: float | None) -> str:
    return _r(value)


def _plain(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _percent(value: float | None, digits: int) -> str:
    return "-" if value is None else f"{100 * value:+.{digits}f}%"


def _share(value: float | None, digits: int = 1) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"
