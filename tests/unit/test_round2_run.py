"""Round 2's full run on made-up data, and every reason it refuses to start."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from lookahead import make_market
from test_backtest import COSTLY
from test_rotation_study import BTC, COINS, LISTS
from test_rotation_study import make_data as rotation_data
from test_round2_trades import FOLDS, GRID, make_signals

from signalbot.config import PROJECT_ROOT, load_config
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.history import load_excluded_candles
from signalbot.research import (
    dataset,
    hold_run,
    matched,
    rotation_study,
    round2,
    round2_run,
    slow_walkforward,
)
from signalbot.research.buyhold import HoldResult
from signalbot.research.dataset import Dataset, build_dataset
from signalbot.research.dev_report import HOLDOUT_NOTE, rule_variants
from signalbot.research.fingerprint import data_fingerprint, settings_fingerprint
from signalbot.research.hold_run import History
from signalbot.research.metrics import Period
from signalbot.research.report import DataSource, write_report
from signalbot.research.round2 import Round2, RunInfo
from signalbot.research.round2_report import side_totals
from signalbot.research.round2_run import (
    NOTE,
    PLAN,
    AlreadyRun,
    BaselinesChanged,
    PlanChanged,
    UncommittedCode,
    build_report,
    check_holds,
    check_grouping,
    check_log,
    check_note,
    check_plan,
    develop_round_2,
    reference_holds,
)
from signalbot.research.trials import TRIAL_LOG, Trial, TrialLog, TrialLogChanged
from signalbot.research.walkforward import Fold
from signalbot.setups.base import LONG, SHORT
from signalbot.setups.relative_strength import ROTATIONS
from signalbot.setups.slow import SLOW_STRATEGIES
from signalbot.version import CodeVersion, last_change

CODE = CodeVersion("c" * 40, False, "r" * 64)
START, END = FOLDS[0].test.start, FOLDS[-1].test.end


@pytest.fixture(scope="module")
def data() -> Dataset:
    """Prices with no edge, plus signals for a few coins."""
    base = rotation_data(seed=7)
    coins = {}
    for number, (name, coin) in enumerate(base.coins.items()):
        market = coin.market
        frame = pd.DataFrame({"close": market.close}, index=GRID)
        signals = {}
        for strategy in SLOW_STRATEGIES.values():
            for order, variant in enumerate(strategy.variants):
                rows = np.arange(208 + 16 * (number + 3 * order), len(GRID) - 10, 16 * 13)
                direction = LONG if number % 2 else SHORT
                table = make_signals(frame, rows, direction)
                distance = variant.stop_atr * table["atr"]  # type: ignore[attr-defined]
                # The same formula as the strategies, so results match exactly.
                table["stop"] = direction * (direction * table["price"] - distance)
                signals[strategy.name, variant.rule] = table if number < 8 else table.iloc[:0]
        coins[name] = replace(
            coin, signals=signals, atr={"4h": 0.01 * market.close}, regime=coin.regime
        )
    return Dataset(GRID, coins)


@pytest.fixture
def study(data: Dataset, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Round2:
    monkeypatch.setattr(round2, "make_folds", lambda: list(FOLDS))
    monkeypatch.setattr(round2, "final_training", lambda: FOLDS[-1].train)
    first, last = (int(row) for row in GRID.get_indexer([START, END]))
    prices = data.coins[BTC].market.last_close[first : last + 1]
    hold = HoldResult(pd.Series(10_000 * prices / prices[0], index=GRID[first : last + 1]), 5, -9)
    return Round2(
        data, LISTS, COSTLY, TrialLog(tmp_path / "trials.jsonl"),
        RunInfo("rules", "settings", {"plan": "approved", "watchlists": "w" * 64}),
        BTC, hold, random_runs=5,
    )  # fmt: skip


def use_every_fold(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no edge, training might not choose anything, so choose the second variant."""

    def second(strategy, scores):  # noqa: ANN001, ANN202
        assert len(scores) == len(strategy.variants)
        return strategy.variants[1]

    monkeypatch.setattr(slow_walkforward, "choose", second)
    monkeypatch.setattr(rotation_study, "choose", second)


def run_everything(study: Round2):  # noqa: ANN201
    trades = [study.run_trades(strategy) for strategy in SLOW_STRATEGIES.values()]
    portfolios = [study.run_rotation(strategy) for strategy in ROTATIONS.values()]
    return trades, portfolios


# --- the full run ---------------------------------------------------------------------------


def test_every_run_is_logged_before_it_starts_and_adds_20_rule_variants(
    study: Round2, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_every_fold(monkeypatch)
    seen: list[tuple[str, str]] = []

    def check(module, name: str) -> None:  # noqa: ANN001
        real = getattr(module, name)

        def spy(*arguments, **options):  # noqa: ANN002, ANN003, ANN202
            last = study.trials.entries()[-1]
            assert last["event"] == "started"
            assert last["details"]["plan"] == "approved"
            seen.append((last["trial"]["strategy"], last["details"]["purpose"]))
            return real(*arguments, **options)

        monkeypatch.setattr(module, name, spy)

    check(slow_walkforward, "train_score")
    check(slow_walkforward, "run_test")
    check(rotation_study, "train_score")
    check(rotation_study, "run_test")
    check(round2, "matched_entries")
    check(round2, "random_portfolios")
    check(round2, "lower_alpha")
    run_everything(study)

    slippage = {"2x slippage", "3x slippage", "round 2 training", "round 2 walk-forward test"}
    for name in ("H1", "H3"):
        assert {p for n, p in seen if n == name} == {
            *slippage, "entry 15 minutes later", "without portfolio limits",
            "matched random entries",
        }  # fmt: skip
    for name in ("H2a", "H2b"):
        assert {p for n, p in seen if n == name} == {
            *slippage, "orders 15 minutes later", "random coins",
            "return not explained by BTC, and results without the best coin or fold",
        }  # fmt: skip
    assert rule_variants(study.trials) == 20
    counts = study.trials.counts()
    # 20 variants, 5 + 4 tests for each kind of strategy, and 4 + 2 other runs.
    assert counts.runs == 20 + 2 * 5 + 2 * 4 + 4 + 2
    assert (counts.failed, counts.variants) == (0, 20 + 4 + 4)


def test_training_is_the_only_time_every_variant_runs(
    study: Round2, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test periods only ever see the chosen variant, from the approved choose function."""
    use_every_fold(monkeypatch)
    real = rotation_study.run_period
    seen = set()

    def spy(data, lists, strategy, variant, btc, period, config, **options):  # noqa: ANN001, ANN003, ANN202
        if period in [fold.test for fold in FOLDS]:
            seen.add(variant.name)
        return real(data, lists, strategy, variant, btc, period, config, **options)

    monkeypatch.setattr(rotation_study, "run_period", spy)
    found = study.run_rotation(ROTATIONS["H2b"])
    assert seen == {found.strategy.variants[1].name}


def test_results_use_the_right_numbers(
    study: Round2, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_every_fold(monkeypatch)
    trades, portfolios = run_everything(study)
    for item in trades:
        main = item.main.result.trades
        assert len(main) > 5
        assert sum(m.trades for m in item.folds.values()) == len(main)
        assert item.random is not None
        assert item.random.trades == len(main)
        assert item.delayed.result.trades != main
        assert item.slippage[2.0].metrics.slippage_r > item.main.metrics.slippage_r
        assert item.final_variant == item.strategy.variants[1].name
    for item in portfolios:
        results = item.results
        assert results.total_return == item.main.total_return
        assert results.active_days == item.main.daily.active.sum()
        assert len(results.folds) == 2
        growth = np.prod([1 + fold.total_return for fold in results.folds])
        assert growth == pytest.approx(1 + results.total_return)
        assert results.btc_max_drawdown == study.btc_hold.max_drawdown
        assert results.double_slippage_return == item.slippage[2.0].total_return
        assert results.double_slippage_return < results.total_return
        longs, shorts = side_totals(item.main)
        assert longs + shorts == pytest.approx(item.main.daily.returns.sum())
        assert (shorts == 0) == (item.name == "H2a")
    assert study.fold_days() == [slice(0, 40), slice(40, 80)]
    np.testing.assert_allclose(study.btc_returns(), study.btc_hold_returns(), rtol=1e-9)
    prices = study.data.coins[BTC].market.last_close
    first = int(GRID.get_indexer([START])[0])
    assert study.btc_returns()[0] == pytest.approx(prices[first + 96] / prices[first] - 1)


def test_a_failed_run_stays_in_the_log(
    study: Round2, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_, **__):  # noqa: ANN002, ANN003, ANN202
        raise MemoryError("stopped")

    monkeypatch.setattr(rotation_study, "train_score", fail)
    with pytest.raises(MemoryError):
        study.run_rotation(ROTATIONS["H2a"])
    assert study.trials.counts().failed == 1
    monkeypatch.setattr(slow_walkforward, "train_score", fail)
    with pytest.raises(MemoryError):
        study.run_trades(SLOW_STRATEGIES["H1"])
    assert study.trials.counts().failed == 2


@pytest.mark.parametrize("chosen", [True, False])
def test_full_report(
    study: Round2, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chosen: bool
) -> None:
    if chosen:
        use_every_fold(monkeypatch)
    else:
        for module in (slow_walkforward, rotation_study):
            monkeypatch.setattr(module, "choose", lambda *_: None)
    trades, portfolios = run_everything(study)
    if not chosen:
        for item in [*trades, *portfolios]:
            assert item.random is None
            assert not item.passed
        for item in trades:
            assert not any(check.passed for check in item.checks)
    holds = {"BTC": study.btc_hold, "Each month's watchlist, equal amounts": study.btc_hold}
    path = tmp_path / "round-2.md"
    report = build_report(
        study, trades, portfolios, holds, CODE, "d" * 64, END,
        [DataSource("Candles", "made up", START, END)], load_excluded_candles(), path,
    )  # fmt: skip
    write_report(report, path)
    text = path.read_text(encoding="utf-8")
    assert text.splitlines()[2].startswith("> **Survivorship bias:**")
    for heading in (
        "## Result", "### H1 and H3: pass rules", "### H2a and H2b: pass rules",
        "### Compared with buy and hold", "## Chosen variants",
        "## H1 and H3: before costs, costs and after costs",
        "### H1 and H3: training results for every variant", "### H1 and H3: random entries",
        "## H2a and H2b: before costs, costs and after costs",
        "### H2a and H2b: training results for every variant",
        "### H2a and H2b: random coins", "## H2b, walk-forward", "### Longs and shorts",
        "## December 2023 list: DOT or SUI", "## Excluded archive candles", "## Data sources",
        "## Signal frequency",
    ):  # fmt: skip
        assert text.count(f"{heading}\n") >= 1, heading
    assert text.count("not evidence of an edge") == 2
    assert text.count(HOLDOUT_NOTE) == 1
    for wrong in ("still unused", "untouched", "hasn't been opened"):
        assert wrong not in text
    assert "**Rule variants: 176 before round 2, and 20 now.**" in text
    assert "**This check passes:**" in text
    assert "2b58dd949d8a" in text
    assert "nan" not in text.lower().replace("binance", "")
    assert " inf" not in text
    # Every variant has a training row.
    for strategy in [*SLOW_STRATEGIES.values(), *ROTATIONS.values()]:
        for variant in strategy.variants:
            assert f"| {strategy.name} | {variant.name} |" in text
    width = None
    for line in text.splitlines():
        if not line.startswith("|"):
            width = None
        else:
            cells = line.count("|") - line.count("\\|")
            width = width or cells
            assert cells == width, line
    images = [part.split(")")[0] for part in text.split("](")[1:] if ".png)" in part]
    assert len(images) == 4
    assert all((tmp_path / image).is_file() for image in images)
    if not chosen:
        assert "**No edge found." in text


@pytest.mark.parametrize("chosen", [True, False])
def test_h2_only_report(
    study: Round2, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chosen: bool
) -> None:
    if chosen:
        use_every_fold(monkeypatch)
    else:
        monkeypatch.setattr(rotation_study, "choose", lambda *_: None)
    portfolios = [study.run_rotation(ROTATIONS[name]) for name in round2_run.H2_RUN]
    holds = {"BTC": study.btc_hold, "Each month's watchlist, equal amounts": study.btc_hold}
    path = tmp_path / "h2.md"
    report = build_report(
        study, [], portfolios, holds, CODE, "d" * 64, END,
        [DataSource("Candles", "made up", START, END)], load_excluded_candles(), path,
    )  # fmt: skip
    write_report(report, path)
    text = path.read_text(encoding="utf-8")
    check_h2_only_text(text)
    assert "**Rule variants: 176 before round 2, and 8 now.**" in text
    assert f"**Period:** {START:%Y-%m-%d %H:%M} to {END:%Y-%m-%d %H:%M} UTC" in text
    for strategy in ROTATIONS.values():
        for variant in strategy.variants:
            assert f"| {strategy.name} | {variant.name} |" in text
    assert "nan" not in text.lower().replace("binance", "")
    assert " inf" not in text
    images = [part.split(")")[0] for part in text.split("](")[1:] if ".png)" in part]
    assert len(images) == 2
    assert all((tmp_path / image).is_file() for image in images)
    if not chosen:
        assert "**No edge found. No strategy that was run passed" in text


def check_h2_only_text(text: str) -> None:
    """It says why H1 and H3 weren't run, and shows no results for them."""
    assert text.startswith("# Phase 2, round 2 development report: H2a and H2b\n")
    assert text.count("H1 and H3 weren't run on real data") == 1
    assert "The pass limits still allow for four strategies" in text
    assert "There are no trades per week" in text
    assert text.count(HOLDOUT_NOTE) == 1
    assert round2_run.NOTE_SHA256 in text
    assert round2_run.PLAN_SHA256 in text
    for heading in (
        "## Result", "### H2a and H2b: pass rules", "### Compared with buy and hold",
        "## Chosen variants", "## H2a and H2b: before costs, costs and after costs",
        "### H2a and H2b: training results for every variant",
        "### H2a and H2b: random coins", "## H2a, walk-forward", "## H2b, walk-forward",
        "## December 2023 list: DOT or SUI", "## Excluded archive candles", "## Data sources",
    ):  # fmt: skip
        assert text.count(f"{heading}\n") >= 1, heading
    for wrong in (
        "# H1", "# H3", "| H1 ", "| H3 ", "## Results", "## Signal frequency",
        "95% ranges", "0.5% per trade", "H1 needs at least",
    ):  # fmt: skip
        assert wrong not in text, wrong
    width = None
    for line in text.splitlines():
        if not line.startswith("|"):
            width = None
        else:
            cells = line.count("|") - line.count("\\|")
            width = width or cells
            assert cells == width, line


def test_passing_never_approves_paper_trading_or_the_holdout(
    study: Round2, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_every_fold(monkeypatch)
    found = study.run_trades(SLOW_STRATEGIES["H1"])
    passed = replace(
        found, checks=tuple(replace(check, passed=True) for check in found.checks)
    )
    text = " ".join(round2_run.summary([passed], [], {}, None, 176, 196))
    assert "**H1 passed every development test.**" in text
    assert "isn't approval for the holdout, paper trading or real money" in text
    assert "only after the user approves a separate plan" in text
    assert "no real-money signals until paper trading passes" in text
    assert HOLDOUT_NOTE in text


# --- refusing to start ---------------------------------------------------------------------------------


def test_the_real_plan_is_the_approved_one(tmp_path: Path) -> None:
    check_plan(round2_run.PLAN_COMMIT)
    with pytest.raises(PlanChanged, match="last changed"):
        check_plan("0" * 40)
    changed = tmp_path / "plan.md"
    original = PLAN.read_bytes().replace(b"\r\n", b"\n")
    changed.write_bytes(original.replace(b"\n", b"\r\n"))
    check_plan(round2_run.PLAN_COMMIT, changed)  # only the line endings changed
    changed.write_bytes(original.replace(b"at least 100 trades", b"at least 10 trades", 1) + b" ")
    with pytest.raises(PlanChanged, match="doesn't match"):
        check_plan(round2_run.PLAN_COMMIT, changed)


def test_the_real_note_is_the_approved_one(tmp_path: Path) -> None:
    check_note(round2_run.NOTE_COMMIT)
    with pytest.raises(PlanChanged, match="the note was last changed"):
        check_note(round2_run.PLAN_COMMIT)
    changed = tmp_path / "note.md"
    original = NOTE.read_bytes().replace(b"\r\n", b"\n")
    changed.write_bytes(original.replace(b"\n", b"\r\n"))
    check_note(round2_run.NOTE_COMMIT, changed)  # only the line endings changed
    changed.write_bytes(original + b" ")
    with pytest.raises(PlanChanged, match="doesn't match the approved note"):
        check_note(round2_run.NOTE_COMMIT, changed)
    assert round2_run.H2_RUN == tuple(ROTATIONS) == ("H2a", "H2b")
    assert round2_run.RUN_NOW == tuple(SLOW_STRATEGIES) == ("H1", "H3")


def test_the_real_grouping_document_is_the_approved_one(tmp_path: Path) -> None:
    check_grouping(round2_run.GROUPING_COMMIT)
    assert round2_run.GROUPING_COMMIT.startswith("8800b9f")
    with pytest.raises(PlanChanged, match="grouped matching document was last changed"):
        check_grouping(round2_run.NOTE_COMMIT)
    changed = tmp_path / "grouping.md"
    original = round2_run.GROUPING.read_bytes().replace(b"\r\n", b"\n")
    changed.write_bytes(original.replace(b"\n", b"\r\n"))
    check_grouping(round2_run.GROUPING_COMMIT, changed)
    changed.write_bytes(original.replace(b"Within 24 hours", b"Within 48 hours", 1))
    with pytest.raises(PlanChanged, match="doesn't match the approved grouped"):
        check_grouping(round2_run.GROUPING_COMMIT, changed)


def test_the_h1_and_h3_report_never_replaces_the_h2_report() -> None:
    assert round2_run.REPORT != round2_run.H2_REPORT
    assert round2_run.REPORT.name == "phase-2-round-2-h1-h3-report.md"
    assert round2_run.H2_REPORT.is_file()


def test_the_plan_commit_comes_from_git() -> None:
    found = last_change(PROJECT_ROOT / "pyproject.toml")
    assert len(found) == 40
    assert last_change(PROJECT_ROOT / "does-not-exist") == ""


ROUND_1_LINES, H2_LINES = 1520, 1564


def copied_log(tmp_path: Path, lines: int = H2_LINES) -> TrialLog:
    """The log up to the end of the H2 run, without anything added later."""
    path = tmp_path / "log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    found = TRIAL_LOG.read_text(encoding="utf-8").splitlines()[:lines]
    path.write_text("\n".join(found) + "\n", encoding="utf-8", newline="\n")
    return TrialLog(path)


def test_the_log_must_have_the_complete_h2_run_and_184_rule_variants(tmp_path: Path) -> None:
    trials = copied_log(tmp_path)
    check_log(trials)
    assert rule_variants(trials) == 184
    with pytest.raises(AlreadyRun, match="complete H2 run"):
        check_log(copied_log(tmp_path / "a", ROUND_1_LINES))
    (tmp_path / "b").mkdir()
    with pytest.raises(AlreadyRun, match="complete H2 run"):
        check_log(copied_log(tmp_path / "b", H2_LINES - 1))  # the last run didn't finish
    with pytest.raises(AlreadyRun, match="complete H2 run"):
        check_log(TrialLog(tmp_path / "empty.jsonl"))
    with trials.record(Trial("B-1h", "another", "none", "r", "s"), {}):
        pass
    with pytest.raises(AlreadyRun, match="185 rule variants"):
        check_log(trials)


@pytest.mark.parametrize(
    ("strategy", "details"),
    [
        ("H1", {}),
        ("H3", {"note": round2_run.NOTE_SHA256}),
        ("H2b", {}),
        ("H2a", {"note": round2_run.NOTE_SHA256, "grouping": "x"}),
        ("buy-and-hold", {"plan": "approved"}),
    ],
)
def test_h1_and_h3_cannot_run_twice_and_h2_never_runs_again(
    tmp_path: Path, strategy: str, details: dict[str, str]
) -> None:
    trials = copied_log(tmp_path)
    variant = "buy-and-hold baseline" if strategy == "buy-and-hold" else "x"
    with pytest.raises(MemoryError):
        with trials.record(Trial(strategy, variant, "none", "r", "s"), details):
            raise MemoryError
    with pytest.raises(AlreadyRun, match="already been run"):
        check_log(trials)


def test_a_changed_log_is_refused(tmp_path: Path) -> None:
    trials = copied_log(tmp_path)
    text = trials.path.read_text(encoding="utf-8")
    trials.path.write_text(text.replace('"trades": 390', '"trades": 391', 1), encoding="utf-8")
    with pytest.raises(TrialLogChanged):
        check_log(trials)


def test_baselines_must_match_round_1_exactly(tmp_path: Path) -> None:
    inputs, expected = reference_holds(copied_log(tmp_path))
    assert reference_holds(copied_log(tmp_path / "x", ROUND_1_LINES)) == (inputs, expected)
    assert set(inputs) == {"data", "watchlists", "data_until", "settings"}
    assert expected["BTC"]["total_return"] == pytest.approx(1.425, abs=1e-3)
    assert expected["Each month's watchlist, equal amounts"]["total_return"] < -0.25

    def hold(values: dict) -> HoldResult:
        # These two values set both the total return and drawdown.
        result = HoldResult(
            pd.Series([1.0, 1.0]), values["costs"], values["funding"], values["lowest_cash"],
            values["highest_exposure"], values["cover_sales"],
        )  # fmt: skip
        return result

    simple = {
        name: {key: value for key, value in values.items()
               if key not in ("total_return", "max_drawdown")}
        for name, values in expected.items()
    }  # fmt: skip
    holds = {name: hold(values) for name, values in expected.items()}
    check_holds(holds, simple)
    with pytest.raises(BaselinesChanged, match="max_drawdown is 0.0"):
        check_holds(holds, expected)
    wrong = {**holds, "BTC": replace(holds["BTC"], costs=holds["BTC"].costs + 1e-9)}
    with pytest.raises(BaselinesChanged, match="costs"):
        check_holds(wrong, simple)
    with pytest.raises(BaselinesChanged, match="different baselines"):
        check_holds({"BTC": holds["BTC"]}, simple)
    with pytest.raises(BaselinesChanged, match="aren't in the log"):
        reference_holds(TrialLog(tmp_path / "empty.jsonl"))


def test_nothing_is_read_if_the_code_plan_or_log_is_wrong(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: object) -> None:
        raise AssertionError("data was read")

    monkeypatch.setattr(round2_run, "load_history", fail)
    monkeypatch.setattr(round2_run, "TRIAL_LOG", copied_log(tmp_path).path)
    good = round2_run.PLAN_COMMIT

    def start(
        code: CodeVersion,
        plan_commit: str,
        note_commit: str = round2_run.NOTE_COMMIT,
        grouping_commit: str = round2_run.GROUPING_COMMIT,
    ) -> None:
        develop_round_2(None, None, code, plan_commit, note_commit, grouping_commit)  # type: ignore[arg-type]

    with pytest.raises(UncommittedCode):
        start(replace(CODE, uncommitted_changes=True), good)
    with pytest.raises(PlanChanged):
        start(CODE, "0" * 40)
    with pytest.raises(PlanChanged, match="the note"):
        start(CODE, good, "0" * 40)
    with pytest.raises(PlanChanged, match="grouped matching"):
        start(CODE, good, round2_run.NOTE_COMMIT, "0" * 40)
    with pytest.raises(AssertionError, match="data was read"):
        start(CODE, good)
    with TrialLog(round2_run.TRIAL_LOG).record(Trial("H1", "x", "none", "r", "s"), {}):
        pass
    with pytest.raises(AlreadyRun):
        start(CODE, good)


NAMES = ("BTCUSDT", *(f"C{number:02}USDT" for number in range(19)))


def test_the_whole_command_on_made_up_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything except the database. The real run happens only once.

    Only H1 and H3 run, after the complete H2 run, and the H2 report isn't touched.
    """
    source = make_market(days=212, coins=NAMES, seed=3)
    june, july, end = (pd.Timestamp(f"2026-0{m}-01", tz="UTC") for m in (6, 7, 8))
    april = pd.Timestamp("2026-04-15", tz="UTC")
    assert source.end == end
    folds = [
        Fold("1: first", Period(april, june), Period(june, july)),
        Fold("2: second", Period(april + pd.DateOffset(days=16), july), Period(july, end)),
    ]
    months = pd.date_range("2026-04-01", "2026-07-01", freq="MS")

    def history(_: object) -> History:
        # A coin that stops trading, and one with missing candles and funding.
        candles = {name: frame.copy() for name, frame in source.candles.items()}
        candles["C05USDT"].loc[june + pd.Timedelta(days=9) :, "volume"] = 0.0
        candles["C06USDT"] = candles["C06USDT"].drop(candles["C06USDT"].index[15_000:15_010])
        funding = {name: source.coin(name).funding for name in NAMES}
        gap = (june + pd.Timedelta("4h"), june + pd.Timedelta("12h"))
        rates = funding["C07USDT"].rates
        missing = rates[(rates.index <= gap[0]) | (rates.index >= gap[1])]
        funding["C07USDT"] = FundingHistory(missing, (gap,))
        return History(end, {m.date(): NAMES for m in months}, NAMES, {}, candles, funding)

    made = history(None)
    config = load_config()
    start = {"start": april, "end": end, "btc": "BTCUSDT", "block_alt_longs": True}
    markets = build_dataset(made.candles, made.funding, made.lists, [], **start).markets
    holds = hold_run.run_holds(
        markets, made.lists, config.backtest, june, end, TrialLog(tmp_path / "other.jsonl"),
        rules="r", settings="s", details={},
    )  # fmt: skip
    expected = {
        name: {key: getattr(hold, key) for key in ("total_return", "max_drawdown", "costs")}
        for name, hold in holds.items()
    }
    inputs = {
        "data": data_fingerprint(made.candles, made.funding),
        "watchlists": hold_run.lists_fingerprint(made.lists),
        "data_until": end.isoformat(),
        "settings": settings_fingerprint(config.backtest, config.regime),
    }
    trials = copied_log(tmp_path)
    h2_report = round2_run.H2_REPORT.read_bytes()
    for name, value in {
        "load_history": history,
        "TRIAL_LOG": trials.path,
        "REPORT": tmp_path / "report.md",
        "TRADES": tmp_path / "trades.csv",
        "DEVELOPMENT_START": april,
        "DEVELOPMENT_END": end,
        "make_folds": lambda: list(folds),
        "reference_holds": lambda _: (inputs, expected),
    }.items():
        monkeypatch.setattr(round2_run, name, value)
    monkeypatch.setattr(round2, "make_folds", lambda: list(folds))
    monkeypatch.setattr(round2, "final_training", lambda: folds[-1].train)
    monkeypatch.setattr(round2.Round2.__init__, "__defaults__", (3,))
    use_every_fold(monkeypatch)

    def never(*_: object, **__: object) -> None:
        raise AssertionError("H2 was run again")

    monkeypatch.setattr(round2.Round2, "run_rotation", never)

    def command() -> Path:
        return develop_round_2(
            None, config, CODE, round2_run.PLAN_COMMIT, round2_run.NOTE_COMMIT,
            round2_run.GROUPING_COMMIT,
        )  # fmt: skip

    path = command()
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Phase 2, round 2 development report: H1 and H3\n")
    assert "**Rule variants: 184 before round 2, and 196 now.**" not in text
    assert "**Rule variants: 176 before round 2, and 196 now.**" in text
    assert rule_variants(trials) == 196
    assert "They affect these coins: C07." in text
    assert text.count("H2a and H2b aren't in this run.") == 1
    assert round2_run.GROUPING_SHA256 in text
    assert "### H1 and H3: random entries" in text and "Unmatched groups" in text
    # All eight calibration cases and the waves note, which says a pass needs more.
    assert "## Calibration of the random tests on made-up data" in text
    for case in (
        "| H1 separate | 4 | 20 | 4 |", "| H1 clustered | 1 | 16 | 1 |",
        "| H1 nearby | 1 | 17 | 1 |", "| H1 waves | 5 | 24 | 5 |",
        "| H3 separate | 4 | 15 | 4 |", "| H3 clustered | 4 | 16 | 4 |",
        "| H3 nearby | 2 | 16 | 2 |", "| H3 waves | 8 | 26 | 8 |", "| Waves | 13 | 50 | 13 |",
    ):  # fmt: skip
        assert case in text, case
    assert text.count("the waves cases were 1 below their limits") == 2
    assert "needs the holdout or paper trading before it means anything" in text
    # Every test trade is saved, and matches the log.
    rows = (tmp_path / "trades.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0] == (
        "strategy,symbol,direction,fold,signal_time,entry_time,exit_time,exit_reason,"
        "gross_r,net_r"
    )
    logged = {
        e["trial"]["strategy"]: e["run"]
        for e in trials.entries()[1564:]
        if e["event"] == "started" and e["details"].get("purpose") == "round 2 walk-forward test"
    }
    results = {e["run"]: e["result"] for e in trials.entries() if e["event"] == "finished"}
    for name in ("H1", "H3"):
        mine = [row.split(",") for row in rows[1:] if row.startswith(f"{name},")]
        assert len(mine) == results[logged[name]]["trades"]
        assert mine == sorted(mine, key=lambda r: (r[4], r[1]))
        if mine:
            net = sum(float(r[9]) for r in mine) / len(mine)
            assert net == pytest.approx(results[logged[name]]["expectancy_r"], abs=1e-12)
    for wrong in ("| H2a ", "| H2b ", "## H2a", "## H2b", "H2a and H2b need"):
        assert wrong not in text, wrong
    entries = [e for e in trials.entries() if e["event"] == "started"][782:]
    assert all(e["details"]["plan"] == round2_run.PLAN_SHA256 for e in entries)
    assert all(e["details"]["grouping"] == round2_run.GROUPING_SHA256 for e in entries)
    assert all(e["details"]["grouping_commit"] == round2_run.GROUPING_COMMIT for e in entries)
    assert all("note" not in e["details"] for e in entries)
    # The baselines come first. Then H1 (8 variants) and H3 (4), each with 5 tests, and
    # random entries if it had any test trades.
    finished = {e["run"]: e["result"] for e in trials.entries() if e["event"] == "finished"}

    def runs(name: str, variants: int) -> list[str]:
        mine = [e for e in entries if e["trial"]["strategy"] == name]
        main = next(e for e in mine if e["details"]["purpose"] == "round 2 walk-forward test")
        random = [e for e in mine if e["details"]["purpose"] == "matched random entries"]
        assert len(random) == (finished[main["run"]]["trades"] > 0)
        return [name] * (variants + 5 + len(random))

    assert [e["trial"]["strategy"] for e in entries] == (
        ["buy-and-hold"] * 2 + runs("H1", 8) + runs("H3", 4)
    )
    assert any(e["details"]["purpose"] == "matched random entries" for e in entries)
    assert trials.counts().failed == 0
    assert round2_run.H2_REPORT.read_bytes() == h2_report
    with pytest.raises(AlreadyRun):
        command()

    # A baseline that doesn't match stops the run before any strategy.
    second = tmp_path / "second"
    second.mkdir()
    other = copied_log(second)
    monkeypatch.setattr(round2_run, "TRIAL_LOG", other.path)
    expected["BTC"]["costs"] += 1e-9
    with pytest.raises(BaselinesChanged, match="costs"):
        command()
    assert rule_variants(other) == 184
    # Different data stops it before anything runs.
    third = tmp_path / "third"
    third.mkdir()
    untouched = copied_log(third)
    monkeypatch.setattr(round2_run, "TRIAL_LOG", untouched.path)
    inputs["data"] = "d" * 64
    with pytest.raises(BaselinesChanged, match="don't match round 1"):
        command()
    assert untouched.counts().runs == 782


def test_random_runs_match_the_plan() -> None:
    assert matched.RANDOM_RUNS == rotation_study.RANDOM_RUNS == 1000
    assert json.dumps(round2.SLIPPAGE_TESTS) == "[2.0, 3.0]"
    assert len(COINS) == 20
