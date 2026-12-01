"""Write backtest results as a markdown report with PNG charts."""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from signalbot.backtest.engine import BacktestResult
from signalbot.backtest.market import CoinMarket
from signalbot.backtest.trade import Trade
from signalbot.config import BacktestConfig
from signalbot.research.charts import equity_chart
from signalbot.research.metrics import SMALL_SAMPLE, Metrics, Period, by_group, calculate, split
from signalbot.research.trials import TrialCounts
from signalbot.version import CodeVersion

GROUPS = (
    ("Direction", "direction"),
    ("Regime at the signal", "regime"),
    ("Coin", "symbol"),
    ("Year of entry", "year"),
)


@dataclass(frozen=True)
class DataSource:
    name: str
    source: str
    first: datetime
    last: datetime


@dataclass(frozen=True)
class StrategyResult:
    name: str
    variant: str
    result: BacktestResult
    markets: Mapping[str, CoinMarket]
    config: BacktestConfig
    period: Period
    folds: Mapping[str, Period] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # The equity curve would include these, but the tables wouldn't.
        if any(
            not self.period.start <= trade.entry_time < self.period.end
            for trade in self.result.trades
        ):
            raise ValueError("some trades enter outside the report's period")


@dataclass(frozen=True)
class Report:
    title: str
    purpose: str
    generated: datetime
    data_as_of: datetime
    code: CodeVersion
    settings: str  # fingerprint
    data: str  # fingerprint
    sources: Sequence[DataSource]
    survivorship: str  # how coins were chosen, and any bias this causes
    trials: TrialCounts
    strategies: Sequence[StrategyResult]
    warnings: Sequence[str] = ()
    # Markdown lines: shown after the header, and after the strategies.
    summary: Sequence[str] = ()
    sections: Sequence[str] = ()
    # Needed if there are no trade strategies to take it from.
    period: Period | None = None

    def __post_init__(self) -> None:
        if not self.survivorship.strip():
            raise ValueError("every report must explain its survivorship bias")
        if not self.sources:
            raise ValueError("every report must list its data sources")
        periods = {(s.period.start, s.period.end) for s in self.strategies}
        if self.period is not None:
            periods.add((self.period.start, self.period.end))
        if len(periods) != 1:
            raise ValueError("every strategy must cover the same period")


def write_report(report: Report, path: Path) -> None:
    """Write the report to `path`, with its charts in a folder beside it."""
    charts = path.parent / f"{path.stem}-charts"
    lines = [
        f"# {report.title}",
        "",
        *_header(report),
        *report.summary,
        *_sources(report),
        *(_overview(report) if report.strategies else []),
    ]
    for strategy in report.strategies:
        image = charts / f"{_slug(f'{strategy.name}-{strategy.variant}')}.png"
        period = strategy.period
        equity = strategy.result.equity
        equity_chart(
            equity[equity.index >= period.start],
            f"{strategy.name}, {strategy.variant}",
            image,
        )
        lines += _strategy(strategy, f"{charts.name}/{image.name}")
    lines += report.sections
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")


def _header(report: Report) -> list[str]:
    period = report.period or report.strategies[0].period
    ranges = " The 95% ranges below don't correct for this." if report.strategies else ""
    changed = " **(with uncommitted changes)**" if report.code.uncommitted_changes else ""
    return [
        f"> **Survivorship bias:** {report.survivorship}",
        "",
        *(line for warning in report.warnings for line in (f"> **Warning:** {warning}", "")),
        f"- **Purpose:** {report.purpose}",
        f"- **Period:** {_time(period.start)} to {_time(period.end)} UTC, not including the end",
        f"- **Data as of:** {_time(report.data_as_of)} UTC",
        f"- **Generated:** {_time(report.generated)} UTC",
        f"- **Code:** commit `{report.code.commit[:12]}`{changed}, "
        f"rules `{report.code.rules[:12]}`",
        f"- **Settings:** `{report.settings[:12]}`. **Data:** `{report.data[:12]}`.",
        f"- **Variants tried so far:** {report.trials.variants}, in {report.trials.runs} runs "
        f"({report.trials.failed} failed or unfinished). **The more variants are tried, the "
        f"more likely it is that one looks good by luck.**{ranges}",
        "",
    ]


def _sources(report: Report) -> list[str]:
    return [
        "## Data sources",
        "",
        *table(
            ["Data", "Source", "First", "Last"],
            [[s.name, s.source, _time(s.first), _time(s.last)] for s in report.sources],
        ),
    ]


def _overview(report: Report) -> list[str]:
    rows = {}
    for item in report.strategies:
        rows[f"{item.name}, {item.variant}"] = _metrics(item)
    weeks = report.strategies[0].period.weeks
    total = sum(metrics.trades for metrics in rows.values())
    per_week = [[name, str(m.trades), f"{m.trades_per_week:.2f}"] for name, m in rows.items()]
    per_week.append(["**All strategies**", f"**{total}**", f"**{total / weeks:.2f}**"])
    return [
        "## Results",
        "",
        "All results are after fees, slippage and funding, unless marked as gross.",
        "",
        *_metric_tables(rows),
        "## Signal frequency",
        "",
        f"The period is {weeks:.1f} weeks long. **Weeks without trades count too.** "
        "These are trades taken, so signals skipped by the cost or portfolio rules don't "
        "count. Each strategy has its own portfolio, so running them all in one portfolio "
        "would give fewer trades than the total.",
        "",
        *table(["Strategy", "Trades", "Trades per week"], per_week),
    ]


def _strategy(item: StrategyResult, image: str) -> list[str]:
    trades = list(item.result.trades)
    lines = [
        f"## {item.name}, {item.variant}",
        "",
        f"![Equity and drawdown for {item.name}, {item.variant}]({image})",
        "",
    ]
    if not trades:
        lines += ["**No trades.**", ""]
    for title, column in GROUPS:
        if trades:
            groups = split(trades, column)
            found = by_group(trades, groups, item.markets, item.config, item.period)
            lines += [f"### {title}", "", *_metric_tables(found)]
    if item.folds:
        lines += ["### Walk-forward fold", "", *_metric_tables(_folds(item, trades))]
    return lines + _skipped(item) + _flags(trades)


def _metrics(item: StrategyResult) -> Metrics:
    equity = item.result.equity
    return calculate(item.result.trades, equity[equity.index >= item.period.start], item.period)


def _folds(item: StrategyResult, trades: list[Trade]) -> dict[str, Metrics]:
    result = {}
    for name, period in item.folds.items():
        chosen = [t for t in trades if period.start <= t.entry_time < period.end]
        # A fold without trades is still shown.
        result |= by_group(trades, {name: chosen}, item.markets, item.config, period)
    return result


def _skipped(item: StrategyResult) -> list[str]:
    reasons = Counter(s.reason for s in item.result.skipped)
    lines = ["### Skipped signals", ""]
    if not reasons:
        return [*lines, "None.", ""]
    rows = [[reason, str(count)] for reason, count in reasons.most_common()]
    return [*lines, *table(["Reason", "Signals"], rows)]


def _flags(trades: list[Trade]) -> list[str]:
    flags = Counter(flag for trade in trades for flag in trade.flags)
    lines = ["### Trades to check", ""]
    if not flags:
        return [*lines, "None.", ""]
    rows = [[flag, str(count)] for flag, count in flags.most_common()]
    return [*lines, *table(["Flag", "Trades"], rows)]


def _metric_tables(rows: Mapping[str, Metrics]) -> list[str]:
    """Two narrower tables, because one would be too wide to read."""
    results = []
    details = []
    for name, m in rows.items():
        label = f"{name} (small sample)" if m.small_sample else name
        interval = "-" if m.interval is None else f"{m.interval[0]:+.2f} to {m.interval[1]:+.2f}"
        no_losses = m.trades and m.profit_factor is None
        results.append(
            [
                label,
                str(m.trades),
                f"{m.trades_per_week:.2f}",
                _percent(m.win_rate),
                _number(m.expectancy_r, "+.3f"),
                interval,
                _number(m.expectancy_percent, "+.3f", "%"),
                "undefined" if no_losses else _number(m.profit_factor, ".2f"),
            ]
        )
        details.append(
            [
                label,
                _number(m.average_gross_r, "+.3f"),
                _number(m.slippage_r, ".3f"),
                _number(m.fees_r, ".3f"),
                _number(m.funding_r, "+.3f"),
                _percent(m.max_drawdown),
                str(m.longest_losing_streak),
                _percent(m.exposure),
            ]
        )
    return [
        *table(
            [
                "", "Trades", "Per week", "Win rate", "Expectancy (R)", "95% range (R)",
                "Expectancy (% of equity)", "Profit factor",
            ],  # fmt: skip
            results,
        ),
        *table(
            [
                "", "Gross R", "Slippage (R)", "Fees (R)", "Funding (R)", "Max drawdown",
                "Longest losing streak", "Exposure",
            ],  # fmt: skip
            details,
        ),
        *(
            [f"*Small sample means under {SMALL_SAMPLE} trades. Don't draw conclusions from it.*", ""]
            if any(m.small_sample for m in rows.values())
            else []
        ),
    ]


def table(headers: list[str], rows: list[list[str]]) -> list[str]:
    def line(cells: list[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"

    return [line(headers), "|" + "---|" * len(headers), *(line(row) for row in rows), ""]


def _number(value: float | None, style: str, suffix: str = "") -> str:
    return "-" if value is None else f"{value:{style}}{suffix}"


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.1f}%"


def _time(value: datetime) -> str:
    return pd.Timestamp(value).tz_convert("UTC").strftime("%Y-%m-%d %H:%M")


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "-", text).strip("-").lower()
