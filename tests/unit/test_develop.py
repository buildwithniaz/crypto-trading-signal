"""The whole of step 9 on made-up data. Every run must be in the trial log."""

import json
from dataclasses import fields, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from lookahead import make_market
from test_backtest import COSTLY, FREE
from test_walkforward import DAY, GRID, START, A, make_data, table

from signalbot.backtest.market import build_market
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.history import load_excluded_candles
from signalbot.marketdata.oi import STATUS_CODES
from signalbot.research import develop, hold_run, run
from signalbot.research.buyhold import buy_and_hold
from signalbot.research.dataset import Dataset, build_dataset
from signalbot.research.dev_report import (
    HOLDOUT_NOTE,
    ExtraResult,
    diagnostic,
    fill_checks,
    rule_variants,
    sections,
    strategy_results,
    summary,
)
from signalbot.research.develop import RunInfo, Study
from signalbot.research.metrics import Period
from signalbot.research.promotion import Check
from signalbot.research.report import DataSource, Report, write_report
from signalbot.research.trials import TrialLog
from signalbot.research.walkforward import Fold
from signalbot.setups.library import STRATEGIES
from signalbot.version import CodeVersion

FOLDS = [
    Fold("1: first", Period(START, START + 30 * DAY), Period(START + 30 * DAY, START + 45 * DAY)),
    Fold(
        "2: second",
        Period(START + 15 * DAY, START + 45 * DAY),
        Period(START + 45 * DAY, START + 60 * DAY),
    ),
]


@pytest.fixture(scope="module")
def data() -> Dataset:
    """Only A's setup, with funding and OI that are sometimes missing."""
    base = make_data({"A": table(1, 0.0004), "B": table(2, 0.0004), "C": table(3, 0.0004)})
    random = np.random.default_rng(5)
    coins = {}
    for name, coin in base.coins.items():
        signals = {}
        for key, found in coin.signals.items():
            size = len(found)
            found = found.assign(
                funding_8h=random.normal(0, 0.001, size),
                funding_above=random.uniform(0, 1, size),
                funding_below=random.uniform(0, 1, size),
                oi_change_4h=random.normal(0, 0.01, size),
                oi_status=random.choice(list(STATUS_CODES.values()), size).astype(float),
            )
            found.loc[found.index[::5], "funding_above"] = np.nan
            signals[key] = found
        coins[name] = replace(coin, signals=signals)
    return Dataset(GRID, coins)


@pytest.fixture
def study(
    data: Dataset, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Study:
    monkeypatch.setattr(develop, "make_folds", lambda: list(FOLDS))
    monkeypatch.setattr(develop, "final_training", lambda: FOLDS[-1].train)
    monkeypatch.setattr(develop, "OI_START", START + DAY)
    log = TrialLog(tmp_path / "trials.jsonl")
    info = RunInfo("rules", "settings", {"data": "made up"})
    return Study(data, FREE, log, info, frozenset({"A", "B"}), random_runs=4)


def test_every_run_is_logged_before_it_starts(
    study: Study, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_test, real_train = develop.run_test, develop.train_score
    real_random = develop.random_entries
    seen = []

    def check(real):  # noqa: ANN001, ANN202
        def spy(*arguments, **options):  # noqa: ANN002, ANN003, ANN202
            last = study.trials.entries()[-1]
            assert last["event"] == "started"
            assert last["details"]["data"] == "made up"
            seen.append(last["details"]["purpose"])
            return real(*arguments, **options)

        return spy

    monkeypatch.setattr(develop, "run_test", check(real_test))
    monkeypatch.setattr(develop, "train_score", check(real_train))
    monkeypatch.setattr(develop, "random_entries", check(real_random))
    result = study.run(A)
    assert result.main.metrics.trades > 0
    for purpose in (
        "walk-forward: training", "walk-forward test", "entry 15 minutes later",
        "2x slippage", "3x slippage", "without portfolio limits", "random-entry baseline",
    ):  # fmt: skip
        assert purpose in seen, purpose
    counts = study.trials.counts()
    assert counts.failed == 0
    # Each of A's six variants, with each of the four filters.
    assert rule_variants(study.trials) == 24
    text = study.trials.path.read_text(encoding="utf-8")
    assert all(json.loads(line) for line in text.splitlines())


def test_training_breakdowns_are_logged_without_extra_runs(study: Study) -> None:
    result = study.run(A)
    entries = study.trials.entries()
    started = {
        e["run"]: e for e in entries
        if e["event"] == "started" and e["details"]["purpose"].endswith(": training")
    }  # fmt: skip
    logged = [e["result"] for e in entries if e["event"] == "finished" and e["run"] in started]
    # Six variants: once for the main choices, and once per filter in each group.
    assert len(logged) == 6 * (1 + 2 + 2 + 4 + 4)
    for windows in logged:
        for values in windows.values():
            if values["trades"]:
                net = (
                    values["gross_r"] - values["slippage_r"] - values["fees_r"]
                    + values["funding_r"]
                )  # fmt: skip
                assert net == pytest.approx(values["expectancy_r"], abs=1e-12)
                assert "highest_slippage" in values
    score = result.choices[0].scores[0]
    assert score.breakdown is not None
    assert logged[0]["1: first"]["gross_r"] == score.breakdown.gross_r
    tests = [
        e["result"] for e in entries
        if e["event"] == "finished" and "profit_factor" in e["result"]
    ]  # fmt: skip
    assert all("highest_slippage" in found for found in tests)


def test_diagnostic_shows_training_even_without_test_trades(
    study: Study, monkeypatch: pytest.MonkeyPatch
) -> None:
    study.config = COSTLY
    monkeypatch.setattr(develop, "choose", lambda *_: None)
    result = study.run(A)
    lines = diagnostic([result])
    assert "| A-1h | 0 (no test trades) | - | - | - | - | - | - |" in lines
    rows = [line for line in lines if line.startswith("| A-1h | ema20-1.5R |")]
    assert len(rows) == 2
    # Two folds and the final window. All have trades.
    assert "| 3 of 3 |" in rows[0]
    scores = [choice.scores[0] for choice in result.choices] + [result.final_scores[0]]
    gross = [score.breakdown.gross_r for score in scores if score.breakdown]
    net = [score.expectancy_r for score in scores if score.expectancy_r is not None]
    assert f"| {np.mean(gross):+.3f}R |" in rows[0]
    assert rows[0].endswith(f"| {np.mean(net):+.3f}R |")
    assert f"| {min(gross):+.3f} to {max(gross):+.3f} |" in rows[1]
    assert rows[1].endswith(f"| {sum(value > 0 for value in net)} of 3 |")
    text = "\n".join(lines)
    assert "**Check:** **Pass**" in text
    assert "training results, not evidence of an edge" in text
    assert "isn't a separate backtest without costs" in text


def test_diagnostic_check_fails_if_one_result_does_not_add_up(study: Study) -> None:
    result = study.run(A)
    assert "**Check:** **Pass**" in "\n".join(diagnostic([result]))
    first, *others = result.choices
    score = first.scores[0]
    assert score.breakdown is not None
    wrong = replace(
        score, breakdown=replace(score.breakdown, fees_r=score.breakdown.fees_r + 1e-6)
    )
    result.choices = (replace(first, scores=(wrong, *first.scores[1:])), *others)
    assert "**Check:** **FAIL**" in "\n".join(diagnostic([result]))
    main = result.main
    result.choices = (first, *others)
    result.main = replace(main, metrics=replace(main.metrics, funding_r=0.5))
    assert "**Check:** **FAIL**" in "\n".join(diagnostic([result]))


def test_fill_checks_show_a_single_terrible_fill(study: Study) -> None:
    result = study.run(A)
    assert "49.00%" not in "\n".join(fill_checks([result]))
    main = result.main
    trades = list(main.result.trades)
    trades[-1] = replace(trades[-1], exit_fill=trades[-1].exit_price * 0.51)
    result.main = replace(main, result=replace(main.result, trades=tuple(trades)))
    lines = fill_checks([result])
    assert any(line.startswith("| A-1h | Normal | 49.00% |") for line in lines)
    assert sum(line.endswith("| 49.00% |") for line in lines) == 1


def test_all_planned_variants_would_make_88() -> None:
    assert 4 * sum(len(strategy.variants) for strategy in STRATEGIES.values()) == 88


def test_failed_run_stays_in_the_log(study: Study, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_, **__):  # noqa: ANN002, ANN003, ANN202
        raise MemoryError("stopped")

    monkeypatch.setattr(develop, "train_score", fail)
    with pytest.raises(MemoryError):
        study.run(A)
    assert study.trials.counts().failed == 1


def test_reruns_keep_the_same_trial_but_record_their_options(study: Study) -> None:
    study.run(A)
    started = [e for e in study.trials.entries() if e["event"] == "started"]
    tests = [
        e for e in started
        if e["trial"]["variant"] == "walk-forward selection" and e["trial"]["filters"] == "none"
        and not e["details"]["purpose"].startswith("comparison")
    ]  # fmt: skip
    assert len(tests) == 5
    assert len({json.dumps(e["trial"], sort_keys=True) for e in tests}) == 1
    assert {e["details"]["slippage_multiplier"] for e in tests} == {1.0, 2.0, 3.0}
    assert [e for e in tests if e["details"].get("entry_delay_bars") == 1]
    assert [e for e in tests if e["details"].get("portfolio") is False]


def test_comparisons_cover_each_group_and_are_never_used_for_promotion(study: Study) -> None:
    result = study.run(A)
    groups: dict[str, list[str]] = {}
    for item in result.comparisons:
        groups.setdefault(item.group, []).append(item.chosen.value)
    assert list(groups.values()) == [
        ["none", "funding"],
        ["none", "funding"],
        # Only the second fold has OI for all of its training.
        ["none", "funding", "oi", "funding+oi"],
        ["none", "funding", "oi", "funding+oi"],
    ]
    for item in result.comparisons:
        assert len(item.choices) == (1 if item.group.startswith("OI") else 2)
    # The first comparison repeats the main test, so the results must match.
    assert result.comparisons[0].metrics == result.main.metrics
    assert result.comparisons[0].choices == result.choices


def test_fold_metrics_include_every_fold_and_add_up(study: Study) -> None:
    result = study.run(A)
    assert list(result.folds) == [fold.name for fold in FOLDS]
    assert sum(m.trades for m in result.folds.values()) == result.main.metrics.trades


def test_strategy_without_a_choice_is_rejected_not_an_error(
    study: Study, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(develop, "choose", lambda *_: None)
    result = study.run(A)
    assert result.main.metrics.trades == 0
    assert result.random is None
    assert not result.passed
    assert not any(check.passed for check in result.checks)


@pytest.mark.parametrize("trades", [True, False])
def test_full_report(
    study: Study, data: Dataset, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, trades: bool
) -> None:
    if not trades:
        monkeypatch.setattr(develop, "choose", lambda *_: None)
    study.config = COSTLY if trades else FREE
    result = study.run(A)
    start, end = FOLDS[0].test.start, FOLDS[-1].test.end
    # Start on the first day of a month, which buy-and-hold needs.
    month = pd.Timestamp("2024-02-01", tz="UTC")
    # A coin with funding from before it starts trading. This used to give NaN.
    late = table(4)
    late.iloc[:-200] = np.nan
    rates = FundingHistory(pd.Series([0.001], index=pd.DatetimeIndex([month + DAY])))
    markets = data.markets | {"LATE": build_market("LATE", late, rates, GRID)}
    holds = {
        "BTC": buy_and_hold(markets, {month.date(): ["A"]}, FREE, month, end),
        "Watchlist": buy_and_hold(markets, {month.date(): ["A", "LATE"]}, FREE, month, end),
    }
    path = tmp_path / "report.md"
    write_report(
        Report(
            title="Test", purpose="Test", generated=end, data_as_of=end,
            code=CodeVersion("c" * 40, False, "r" * 64), settings="s" * 64, data="d" * 64,
            sources=[DataSource("Candles", "made up", start, end)],
            survivorship="Made up.", trials=study.trials.counts(),
            strategies=strategy_results([result], data.markets, study.config),
            summary=[
                *run._two_runs(),
                *summary([result], holds, rule_variants(study.trials)),
                *diagnostic([result]),
            ],
            sections=fill_checks([result]) + sections([result], [ExtraResult("A-1h", result.main.metrics)]),
        ),
        path,
    )  # fmt: skip
    text = path.read_text(encoding="utf-8")
    assert text.splitlines()[2].startswith("> **Survivorship bias:**")
    for heading in (
        "## Result", "### Promotion tests", "### Random entries", "### Buy and hold",
        "## Signal frequency", "### Walk-forward fold", "## Cost and portfolio tests",
        "## Chosen variants", "## Do funding and OI filters help?",
        "## Always-included coins (chosen with hindsight)",
        "## This is the second run", "## Do costs remove a raw edge?", "## Fill checks",
    ):  # fmt: skip
        assert heading in text, heading
    assert text.index("## Result") < text.index("## Data sources")
    assert "**24 rule variants**" in text
    assert "OI survivorship bias" in text
    assert HOLDOUT_NOTE in text
    for wrong in ("still unused", "untouched", "hasn't been opened"):
        assert wrong not in text
    # The explanation of the old bug is the only place that can say "nan".
    assert text.count("`nan`") == 1
    assert "nan" not in text.lower().replace("finance", "").replace("`nan`", "")
    assert "| Strategy | Strategy expectancy |" in text
    # Every table row has the same number of cells as its header.
    width = None
    for line in text.splitlines():
        if not line.startswith("|"):
            width = None
        else:
            cells = line.count("|") - line.count("\\|")
            width = width or cells
            assert cells == width, line
    if not trades:
        assert "**No edge found." in text


# --- the dataset and the real run ----------------------------------------------------


def test_both_results_use_the_approved_holdout_wording(study: Study) -> None:
    result = study.run(A)
    for checks in ([], [Check("x", False, "")]):
        result.checks = checks
        text = " ".join(summary([result], {}, 24))
        assert ("**A-1h passed every" in text) == (not checks)
        assert text.count(HOLDOUT_NOTE) == 1
        assert "unused" not in text
    assert HOLDOUT_NOTE == (
        "No strategy backtests have been run on the holdout. Some data from those dates "
        "was used for data-quality checks and early watchlist work."
    )


def test_dataset_keeps_only_signals_from_listed_months() -> None:
    market = make_market(days=160, coins=("AUSDT", "BTCUSDT"), seed=4, volume_spread=1.5)
    coins = {name: market.coin(name) for name in market.candles}
    months = pd.date_range(START.replace(year=2026), market.end, freq="MS")
    everything = {m.date(): ["AUSDT"] for m in months}
    only_may = {pd.Timestamp("2026-05-01").date(): ["AUSDT"]}

    def build(lists) -> Dataset:  # noqa: ANN001
        return build_dataset(
            market.candles, {n: c.funding for n, c in coins.items()}, lists,
            list(STRATEGIES.values()), start=pd.Timestamp("2026-04-10", tz="UTC"),
            end=market.end, btc="BTCUSDT", block_alt_longs=True,
            open_interest=coins["AUSDT"].open_interest, oi_symbols={"AUSDT": "AUSDT"},
        )  # fmt: skip

    full, may = build(everything), build(only_may)
    assert set(full.coins["AUSDT"].signals) == {
        (s.name, v.rule) for s in STRATEGIES.values() for v in s.variants
    }
    for key, found in full.coins["AUSDT"].signals.items():
        # Nothing from before the grid starts, when the lists also apply.
        assert (found.index >= full.times[0]).all()
        expected = found[(found.index.month == 5)]
        pd.testing.assert_frame_equal(may.coins["AUSDT"].signals[key], expected)
        # Warm-up and 4h regimes are known from the start.
    assert (full.coins["AUSDT"].regime[-100:] != 0).all()
    # BTC sets regimes, but it can't trade if it isn't listed.
    assert all(table.empty for table in full.coins["BTCUSDT"].signals.values())
    found = pd.concat(full.coins["AUSDT"].signals.values())
    assert (found["oi_status"] == STATUS_CODES["ok"]).any()
    assert may.coins["AUSDT"].eligible.sum() == 31 * 96


def test_real_run_refuses_uncommitted_code_before_reading_anything() -> None:
    with pytest.raises(run.UncommittedCode):
        run.develop(None, None, CodeVersion("c", True, "r"))  # type: ignore[arg-type]


def test_buy_and_hold_run_refuses_uncommitted_code_before_reading_anything() -> None:
    with pytest.raises(hold_run.UncommittedCode):
        hold_run.hold_baselines(None, None, CodeVersion("c", True, "r"))  # type: ignore[arg-type]


def test_buy_and_hold_is_logged_before_it_starts_and_is_not_a_rule_variant(
    data: Dataset, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trials = TrialLog(tmp_path / "trials.jsonl")
    month = pd.Timestamp("2024-02-01", tz="UTC")
    markets = data.markets | {"BTCUSDT": data.markets["C"]}
    end = FOLDS[-1].test.end
    real, purposes = hold_run.buy_and_hold, []

    def spy(*arguments):  # noqa: ANN002, ANN202
        last = trials.entries()[-1]
        assert last["event"] == "started"
        purposes.append(last["details"]["purpose"])
        return real(*arguments)

    monkeypatch.setattr(hold_run, "buy_and_hold", spy)
    details = {
        "commit": "c" * 40, "data": "d" * 64, "watchlists": "w" * 64,
        "data_until": end.isoformat(),
    }  # fmt: skip

    def holds():  # noqa: ANN202
        return hold_run.run_holds(
            markets, {month.date(): ["A", "B"]}, COSTLY, month, end, trials,
            rules="r", settings="s", details=details,
        )  # fmt: skip

    found = holds()
    assert purposes == [f"buy-and-hold: {name}" for name in found]
    assert rule_variants(trials) == 0
    assert (trials.counts().variants, trials.counts().runs, trials.counts().failed) == (1, 2, 0)
    results = [e["result"] for e in trials.entries() if e["event"] == "finished"]
    for hold, result in zip(found.values(), results, strict=True):
        assert result["total_return"] == hold.total_return
        assert result["highest_exposure"] == hold.highest_exposure

    source = DataSource("Candles", "made up", month, end)
    code = CodeVersion("c" * 40, False, "r" * 64)

    def text() -> str:
        return "\n".join(
            hold_run.report(found, [source], code, "s" * 64, details, month, end, trials)
        )

    assert text().splitlines()[2].startswith("> **Survivorship bias:**")
    assert "0 rule variants, in 2 runs (0 failed" in text()
    assert text().count("| Yes |") == 2
    assert "made up" in text()
    assert "nan" not in text().lower().replace("binance", "")
    found["BTC"] = replace(found["BTC"], lowest_cash=-5.0, highest_exposure=1.01)
    assert text().count("| **No** |") == 1

    def fail(*_):  # noqa: ANN002, ANN202
        raise MemoryError("stopped")

    monkeypatch.setattr(hold_run, "buy_and_hold", fail)
    with pytest.raises(MemoryError):
        holds()
    assert trials.counts().failed == 1


def test_markets_do_not_depend_on_strategies() -> None:
    """Buy-and-hold prepares its data without strategies, so both must match."""
    source = make_market(days=60, coins=("AUSDT", "BTCUSDT"), seed=4)
    funding = {name: source.coin(name).funding for name in source.candles}

    def build(strategies: list) -> dict:
        return build_dataset(
            source.candles, funding, {}, strategies,
            start=pd.Timestamp("2026-02-01", tz="UTC"), end=source.end, btc="BTCUSDT",
            block_alt_longs=True,
        ).markets  # fmt: skip

    without, full = build([]), build(list(STRATEGIES.values()))
    for name, market in full.items():
        for item in fields(market):
            old, new = getattr(market, item.name), getattr(without[name], item.name)
            if isinstance(old, np.ndarray):
                np.testing.assert_array_equal(new, old)
            elif isinstance(old, pd.DatetimeIndex):
                assert new.equals(old)
            else:
                assert new == old


def test_excluded_candles_and_the_uncertain_list_are_always_reported(study: Study) -> None:
    result = study.run(A)
    excluded = load_excluded_candles()
    lines = run.excluded_section(excluded, always_included=True)
    rows = [line for line in lines if line.startswith("| 20")]
    assert len(rows) == sum(len(times) for times in excluded.values())
    assert "| 2025-01-14 13:30 | every coin |" in rows
    warning = run._warnings(study.data, [result], excluded)[0]
    assert f"{len(excluded['*'])} times are excluded for every coin" in warning

    trade = result.main.result.trades[0]
    entry = replace(
        trade.entry, symbol="DOTUSDT", signal_time=pd.Timestamp("2023-12-31 23:45", tz="UTC")
    )
    later = replace(entry, signal_time=pd.Timestamp("2024-01-01", tz="UTC"))
    trades = tuple(replace(trade, entry=e) for e in (entry, later))
    main = replace(result.main, result=replace(result.main.result, trades=trades))
    table_rows = run._list_check([replace(result, main=main)])
    assert "| A-1h | DOT | 1 |" in table_rows
    assert "| A-1h | SUI | 0 |" in table_rows
