"""A full report, created from made-up trades."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from lookahead import START
from test_backtest import COSTLY, OPTIONS, make_coin, random_tables, run, signal

from signalbot.backtest.engine import BacktestResult
from signalbot.backtest.market import build_market
from signalbot.marketdata.funding import empty_funding
from signalbot.regime.classifier import Regime
from signalbot.research.metrics import Period
from signalbot.research.report import DataSource, Report, StrategyResult, write_report
from signalbot.research.trials import TrialCounts
from signalbot.version import CodeVersion

DAY = pd.Timedelta(days=1)
PERIOD = Period(START, START + 4 * DAY)
BIAS = "The coins were made up for this test."


def made_up_strategy(name: str = "TEST-1h") -> StrategyResult:
    tables, signals = random_tables()
    random = np.random.default_rng(1)
    for table in signals.values():
        table["regime"] = random.choice(
            [float(Regime.TREND_UP), float(Regime.RANGE)], len(table)
        )
    coins = {s: build_market(s, t, empty_funding(), t.index) for s, t in tables.items()}
    # Entries stop before the period ends. Trades can still finish afterwards.
    options = replace(OPTIONS, time_stop=pd.Timedelta(hours=5), entry_end=PERIOD.end)
    result = run(signals, coins, COSTLY, options)
    folds = {
        "1": Period(START, START + 2 * DAY),
        "2": Period(START + 2 * DAY, START + 4 * DAY),
    }
    return StrategyResult(name, "made-up 2R", result, coins, COSTLY, PERIOD, folds)


def make_report(*strategies: StrategyResult, **changes) -> Report:
    values = {
        "title": "Made-up report",
        "purpose": "Test only",
        "generated": START + 10 * DAY,
        "data_as_of": START + 4 * DAY,
        "code": CodeVersion("abcdef1234567890", False, "rules1234567890"),
        "settings": "settings123456",
        "data": "data1234567890",
        "sources": [DataSource("Candles", "made up", START, START + 4 * DAY)],
        "survivorship": BIAS,
        "trials": TrialCounts(22, 30, 2),
        "strategies": strategies,
    }
    return Report(**(values | changes))


def write(tmp_path: Path, report: Report) -> str:
    path = tmp_path / "report.md"
    write_report(report, path)
    return path.read_text(encoding="utf-8")


def cells(text: str, first: str) -> list[str]:
    """The first table row that starts with this text."""
    line = next(line for line in text.splitlines() if line.startswith(f"| {first}"))
    return [cell.strip() for cell in line.strip("|").split("|")]


def test_report_has_everything_the_plan_requires(tmp_path: Path) -> None:
    strategy = made_up_strategy()
    count = len(strategy.result.trades)
    assert count >= 30
    text = write(tmp_path, make_report(strategy, warnings=["Made-up warning."]))
    lines = text.splitlines()

    # The bias warning comes straight after the title.
    assert lines[2] == f"> **Survivorship bias:** {BIAS}"
    for expected in (
        "> **Warning:** Made-up warning.",
        "Data as of:** 2026-01-05 00:00 UTC",
        "commit `abcdef123456`, rules `rules1234567`",
        "Variants tried so far:** 22, in 30 runs (2 failed or unfinished)",
        "| Candles | made up | 2026-01-01 00:00 | 2026-01-05 00:00 |",
        "### Direction", "### Regime at the signal", "### Coin", "### Year of entry",
        "### Walk-forward fold", "### Skipped signals", "### Trades to check",
    ):  # fmt: skip
        assert expected in text, expected
    for header in (
        "Win rate", "Expectancy (R)", "95% range (R)", "Expectancy (% of equity)",
        "Profit factor", "Gross R", "Slippage (R)", "Fees (R)", "Funding (R)",
        "Max drawdown", "Longest losing streak", "Exposure", "Per week",
    ):  # fmt: skip
        assert header in text, header
    assert cells(text, "TEST-1h")[1] == str(count)
    assert {"RANGE (small sample)", "TREND_UP"} & {cells(text, n)[0] for n in ("RANGE", "TREND_UP")}

    chart = tmp_path / "report-charts" / "test-1h-made-up-2r.png"
    assert "(report-charts/test-1h-made-up-2r.png)" in text
    assert chart.read_bytes().startswith(b"\x89PNG")


def test_signal_frequency_per_strategy_and_overall(tmp_path: Path) -> None:
    first, second = made_up_strategy(), replace(made_up_strategy("OTHER-1h"))
    text = write(tmp_path, make_report(first, second))
    section = text[text.index("## Signal frequency") :]
    count = len(first.result.trades)
    weeks = 4 / 7
    assert cells(section, "TEST-1h")[1:] == [str(count), f"{count / weeks:.2f}"]
    assert cells(section, "OTHER-1h")[1:] == [str(count), f"{count / weeks:.2f}"]
    total = cells(section, "**All strategies**")[1:]
    assert total == [f"**{2 * count}**", f"**{2 * count / weeks:.2f}**"]


def test_group_and_fold_trades_add_up_to_the_total(tmp_path: Path) -> None:
    strategy = made_up_strategy()
    text = write(tmp_path, make_report(strategy))
    for title in ("Direction", "Regime at the signal", "Coin", "Walk-forward fold"):
        section = text[text.index(f"### {title}") :]
        table = section.split("\n\n")[1].splitlines()[2:]
        counts = [int(row.split("|")[2]) for row in table]
        assert sum(counts) == len(strategy.result.trades), title


def test_no_trades_is_reported_plainly(tmp_path: Path) -> None:
    coins = {"A": make_coin()}
    empty = StrategyResult(
        "TEST-1h", "none", run({"A": signal([])}, coins), coins, COSTLY, PERIOD,
        {"1": PERIOD},
    )  # fmt: skip
    text = write(tmp_path, make_report(empty))
    assert "**No trades.**" in text
    row = cells(text, "TEST-1h")
    assert row[1:] == ["0", "0.00", "-", "-", "-", "-", "-"]
    fold = text[text.index("### Walk-forward fold") :]
    assert cells(fold, "1")[1] == "0"


def test_profit_factor_without_losses_is_undefined_not_infinite(tmp_path: Path) -> None:
    strategy = made_up_strategy()
    winners = tuple(t for t in strategy.result.trades if t.net > 0)
    assert winners
    result = BacktestResult(winners, (), strategy.result.equity)
    text = write(tmp_path, make_report(replace(strategy, result=result)))
    assert cells(text, "TEST-1h")[7] == "undefined"
    assert "inf" not in text.replace("information", "")


def test_uncommitted_code_is_marked(tmp_path: Path) -> None:
    code = CodeVersion("abcdef1234567890", True, "rules")
    assert "with uncommitted changes" in write(tmp_path, make_report(made_up_strategy(), code=code))


@pytest.mark.parametrize(
    "period",
    [Period(START, START + 2 * DAY), Period(START + 2 * DAY, START + 4 * DAY)],
)
def test_trades_outside_the_period_are_refused(period: Period) -> None:
    with pytest.raises(ValueError, match="outside"):
        replace(made_up_strategy(), period=period)


def test_report_needs_bias_sources_and_one_period() -> None:
    strategy = made_up_strategy()
    with pytest.raises(ValueError, match="survivorship"):
        make_report(strategy, survivorship="  ")
    with pytest.raises(ValueError, match="data sources"):
        make_report(strategy, sources=[])
    other = replace(strategy, period=Period(START, START + 5 * DAY))
    with pytest.raises(ValueError, match="same period"):
        make_report(strategy, other)
    with pytest.raises(ValueError, match="same period"):
        make_report()


def test_a_report_without_trade_strategies_needs_a_period(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="same period"):
        make_report()
    text = write(
        tmp_path, make_report(period=PERIOD, summary=["Summary."], sections=["Section."])
    )
    assert f"**Period:** {PERIOD.start:%Y-%m-%d %H:%M} to {PERIOD.end:%Y-%m-%d %H:%M}" in text
    assert "Summary." in text and "Section." in text and "## Data sources" in text
    for wrong in ("## Results", "## Signal frequency", "95% ranges"):
        assert wrong not in text


def test_the_period_must_match_and_never_changes_a_report_with_strategies(
    tmp_path: Path,
) -> None:
    strategy = made_up_strategy()
    with pytest.raises(ValueError, match="same period"):
        make_report(strategy, period=Period(PERIOD.start, PERIOD.end + DAY))
    without = write(tmp_path, make_report(strategy))
    assert write(tmp_path, make_report(strategy, period=PERIOD)) == without
    assert (
        "**The more variants are tried, the more likely it is that one looks good by luck.** "
        "The 95% ranges below don't correct for this.\n"
    ) in without


def test_same_results_give_the_same_files(tmp_path: Path) -> None:
    for name in ("a", "b"):
        write(tmp_path / name, make_report(made_up_strategy()))
    files = [sorted(p for p in (tmp_path / n).rglob("*") if p.is_file()) for n in ("a", "b")]
    assert len(files[0]) == 2
    assert [p.read_bytes() for p in files[0]] == [p.read_bytes() for p in files[1]]
