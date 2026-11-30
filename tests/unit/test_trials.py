"""Every run is logged, and changes to earlier lines are detected."""

import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from lookahead import make_market

from signalbot.config import PROJECT_ROOT, load_config
from signalbot.marketdata.funding import FundingHistory
from signalbot.research.fingerprint import data_fingerprint, settings_fingerprint
from signalbot.research.trials import TRIAL_LOG, Trial, TrialCounts, TrialLog, TrialLogChanged
from signalbot.version import RULE_PACKAGES, code_version, rules_fingerprint

TRIAL = Trial("A-1h", "ema20-1.5R", "none", "rules", "settings")


@pytest.fixture
def log(tmp_path: Path) -> TrialLog:
    return TrialLog(tmp_path / "folder" / "trials.jsonl")


def run(log: TrialLog, trial: Trial = TRIAL, **details) -> None:
    with log.record(trial, details) as result:
        result["trades"] = 5


def test_start_is_saved_before_the_run_and_the_result_afterwards(log: TrialLog) -> None:
    assert log.entries() == []
    with log.record(TRIAL, {"purpose": "test"}) as result:
        started = log.entries()
        assert [e["event"] for e in started] == ["started"]
        assert started[0]["trial"]["strategy"] == "A-1h"
        assert log.counts() == TrialCounts(1, 1, 1)  # not finished yet
        result["trades"] = 5
    finished = log.entries()[1]
    assert (finished["event"], finished["result"]) == ("finished", {"trades": 5})
    assert finished["run"] == started[0]["run"]
    assert log.counts() == TrialCounts(1, 1, 0)


@pytest.mark.parametrize("error", [ValueError, KeyboardInterrupt])
def test_failed_runs_are_kept_and_counted(log: TrialLog, error: type[BaseException]) -> None:
    with pytest.raises(error), log.record(TRIAL, {}):
        raise error("stopped")
    assert [e["event"] for e in log.entries()] == ["started", "failed"]
    assert log.counts() == TrialCounts(variants=1, runs=1, failed=1)


def test_result_that_cannot_be_saved_still_counts_as_unfinished(log: TrialLog) -> None:
    with pytest.raises(ValueError), log.record(TRIAL, {}) as result:
        result["expectancy"] = float("nan")
    assert log.counts() == TrialCounts(variants=1, runs=1, failed=1)


def test_reruns_count_as_runs_but_any_change_is_a_new_variant(log: TrialLog) -> None:
    run(log)
    run(log, delay=1)
    assert log.counts() == TrialCounts(variants=1, runs=2, failed=0)
    for field in ("strategy", "variant", "filters", "rules", "settings"):
        run(log, replace(TRIAL, **{field: "changed"}))
    assert log.counts() == TrialCounts(variants=6, runs=7, failed=0)


def rewrite(log: TrialLog, change) -> None:  # noqa: ANN001
    lines = log.path.read_text(encoding="utf-8").splitlines()
    text = "\n".join(change(lines)) + "\n"
    log.path.write_text(text, encoding="utf-8", newline="\n")


@pytest.mark.parametrize(
    "change",
    [
        lambda lines: [lines[0].replace("A-1h", "B-1h"), *lines[1:]],
        lambda lines: lines[1:],  # removed the first line
        lambda lines: [lines[0], *lines[2:]],  # removed a middle line
        lambda lines: [lines[1], lines[0], *lines[2:]],
        lambda lines: [lines[0], lines[0], *lines[1:]],
        lambda lines: [*lines, "not json"],
        lambda lines: [*lines, "[]"],
        lambda lines: [*lines, json.dumps({"event": "started"})],
    ],
)
def test_changed_logs_are_refused_and_never_added_to(log: TrialLog, change) -> None:  # noqa: ANN001
    run(log)
    run(log)
    rewrite(log, change)
    before = log.path.read_bytes()
    with pytest.raises(TrialLogChanged):
        log.counts()
    with pytest.raises(TrialLogChanged), log.record(TRIAL, {}):
        pytest.fail("the run must not start")
    assert log.path.read_bytes() == before


def test_incomplete_last_line_is_refused(log: TrialLog) -> None:
    run(log)
    log.path.write_bytes(log.path.read_bytes()[:-1])
    with pytest.raises(TrialLogChanged, match="incomplete"):
        log.entries()


def test_git_line_endings_do_not_break_the_log(log: TrialLog) -> None:
    run(log)
    log.path.write_bytes(log.path.read_bytes().replace(b"\n", b"\r\n"))
    run(log)
    assert log.counts() == TrialCounts(variants=1, runs=2, failed=0)


def test_real_log_is_kept_in_docs_and_unchanged() -> None:
    assert TRIAL_LOG.parent == PROJECT_ROOT / "docs"
    TrialLog(TRIAL_LOG).entries()


# --- fingerprints ----------------------------------------------------------------


def test_data_fingerprint_changes_with_any_input() -> None:
    market = make_market(days=2, coins=("A", "B"))
    candles = dict(market.candles)
    funding = {s: FundingHistory(r) for s, r in market.funding.items()}
    original = data_fingerprint(candles, funding)
    reordered = dict(reversed(candles.items()))
    assert data_fingerprint(reordered, funding) == original

    value = candles["A"].copy()
    value.iloc[5, 3] *= 1 + 1e-15
    moved = candles["A"].set_axis(candles["A"].index + pd.Timedelta(microseconds=1))
    gap = (market.end, market.end)
    changed = [
        (candles | {"A": value}, funding),
        (candles | {"A": moved}, funding),
        (candles | {"A": candles["A"].iloc[:-1]}, funding),
        ({"A": candles["B"], "B": candles["A"]}, funding),
        ({"A": candles["A"]}, funding),
        (candles, {"A": funding["A"]}),
        (candles, funding | {"A": FundingHistory(funding["A"].rates * 2)}),
        (candles, funding | {"A": FundingHistory(funding["A"].rates, (gap,))}),
    ]
    results = [data_fingerprint(*inputs) for inputs in changed]
    assert len({original, *results}) == len(changed) + 1


def test_data_fingerprint_changes_when_a_candle_is_excluded() -> None:
    candles = make_market(days=2).candles
    shorter = {"A": candles["A"].drop(candles["A"].index[50])}
    assert data_fingerprint(shorter, {}) != data_fingerprint(candles, {})


@pytest.mark.parametrize(
    "path", ["config/settings.toml", "config/excluded_candles.csv", "docs/phase-2-trials.jsonl"]
)
def test_git_does_not_ignore_files_that_results_depend_on(path: str) -> None:
    """Git hides ignored files, so the uncommitted-changes check would miss them."""
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "-q", path], cwd=PROJECT_ROOT, check=False
    )
    # 0 means ignored, 1 means not ignored, and anything else is an error.
    assert result.returncode == 1


def test_settings_fingerprint_changes_with_any_setting() -> None:
    config = load_config()
    original = settings_fingerprint(config.backtest, config.regime)
    assert settings_fingerprint(config.backtest, config.regime) == original
    fee = config.backtest.model_copy(update={"taker_fee": 0.0006})
    assert settings_fingerprint(fee, config.regime) != original
    block = config.regime.model_copy(update={"block_alt_longs_in_btc_downtrend": False})
    assert settings_fingerprint(config.backtest, block) != original


def test_rules_fingerprint_ignores_line_endings_but_not_code(tmp_path: Path) -> None:
    folder = tmp_path / "setups"
    folder.mkdir()
    file = folder / "a.py"
    file.write_bytes(b"x = 1\ny = 2\n")
    original = rules_fingerprint(tmp_path)
    file.write_bytes(b"x = 1\r\ny = 2\r\n")
    assert rules_fingerprint(tmp_path) == original
    file.write_bytes(b"x = 1\ny = 3\n")
    assert rules_fingerprint(tmp_path) != original
    file.write_bytes(b"x = 1\ny = 2\n")
    file.rename(folder / "b.py")
    assert rules_fingerprint(tmp_path) != original


def test_code_version_covers_every_package_that_affects_results() -> None:
    source = PROJECT_ROOT / "src" / "signalbot"
    assert all((source / name).is_dir() for name in RULE_PACKAGES)
    version = code_version()
    assert len(version.commit) == 40
    assert version.rules == rules_fingerprint()
    assert set(version.as_dict()) == {"commit", "uncommitted_changes", "rules"}
