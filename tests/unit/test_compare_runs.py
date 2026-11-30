"""The run comparison, using the first run's real log. No backtests are run here."""

import csv
import io
from dataclasses import replace
from typing import Any

import pandas as pd
import pytest

from signalbot.config import PROJECT_ROOT
from signalbot.marketdata.history import load_excluded_candles
from signalbot.research.compare_runs import (
    ALWAYS,
    FIRST_COMMIT,
    FIRST_REPORT,
    FIX,
    NEW_CHOICES,
    NO_CHANGE,
    UNKNOWN,
    Key,
    Logged,
    RunComparison,
    load_run,
    positive_folds,
)
from signalbot.research.trials import TRIAL_LOG, TrialLog
from signalbot.research.walkforward import make_folds
from signalbot.setups.library import STRATEGIES

SELECTION = "walk-forward selection"
MAIN = Key("walk-forward test", "B-1h", SELECTION, "none")
REPORT = (PROJECT_ROOT / "docs" / FIRST_REPORT).read_text(encoding="utf-8")
EXCLUDED = {time for times in load_excluded_candles().values() for time in times}


@pytest.fixture(scope="module")
def entries() -> list[dict[str, Any]]:
    return TrialLog(TRIAL_LOG).entries()


@pytest.fixture(scope="module")
def first(entries: list[dict[str, Any]]) -> dict[Key, Logged]:
    return load_run(entries, FIRST_COMMIT)


def compare(first: dict[Key, Logged], rerun: dict[Key, Logged]) -> RunComparison:
    return RunComparison(
        first, rerun, list(STRATEGIES.values()), make_folds(), EXCLUDED, REPORT
    )


def edited(run: dict[Key, Logged], key: Key, **values: Any) -> dict[Key, Logged]:
    return run | {key: replace(run[key], result={**run[key].result, **values})}


def text(comparison: RunComparison) -> str:
    checks = {s.name: comparison.first_checks(s) for s in STRATEGIES.values()}
    return "\n".join(comparison.sections(checks))


# --- reading the log ------------------------------------------------------------------


def test_the_first_run_leaves_out_its_replay(
    entries: list[dict[str, Any]], first: dict[Key, Logged]
) -> None:
    started = [
        e for e in entries
        if e["event"] == "started" and e["details"]["commit"].startswith(FIRST_COMMIT)
    ]  # fmt: skip
    assert len(started) == 379
    assert len(first) == 378
    assert not any(key.purpose.startswith("diagnostic replay") for key in first)


def test_missing_repeated_or_unfinished_tests_are_errors(
    entries: list[dict[str, Any]]
) -> None:
    with pytest.raises(ValueError, match="no runs"):
        load_run(entries, "0000000")
    with pytest.raises(ValueError, match="twice"):
        load_run([*entries, entries[0] | {"run": "again"}], FIRST_COMMIT)
    finished = next(n for n, e in enumerate(entries) if e["event"] == "finished")
    with pytest.raises(ValueError, match="didn't finish"):
        load_run(entries[:finished] + entries[finished + 1 :], FIRST_COMMIT)


def test_recalculated_first_decisions_match_every_cell_in_its_report(
    first: dict[Key, Logged]
) -> None:
    comparison = compare(first, first)
    names = list(STRATEGIES)
    checks = {name: comparison.first_checks(STRATEGIES[name]) for name in names}
    for index, check in enumerate(checks[names[0]]):
        cells = [
            f"{'Pass' if checks[n][index].passed else '**Fail**'}: {checks[n][index].detail}"
            for n in names
        ]
        assert f"| {check.name} | {' | '.join(cells)} |" in REPORT.splitlines()


def test_positive_folds_are_matched_to_their_strategy() -> None:
    report = (
        "| Test | X | Y |\n|---|---|---|\n"
        "| Positive in at least 7 of 12 folds | **Fail**: 3 of 12 | Pass: 8 of 12 |\n"
    )
    assert positive_folds(report) == {"X": (3, 12), "Y": (8, 12)}
    with pytest.raises(ValueError, match="positive folds"):
        positive_folds("nothing here")
    with pytest.raises(ValueError, match="positive folds"):
        positive_folds(report.replace("3 of 12", "unknown"))


# --- comparing --------------------------------------------------------------------------


def test_identical_runs_show_both_values_and_no_changes(first: dict[Key, Logged]) -> None:
    # The rerun logs extra diagnostic values, which aren't changes.
    rerun = {
        key: replace(logged, result={**logged.result, "highest_slippage": 0.01})
        for key, logged in first.items()
        if not key.purpose.endswith(": training")
    }
    comparison = compare(first, first | rerun)
    assert all(comparison._why(key) == NO_CHANGE for key in rerun)
    found = text(comparison)
    assert "**0 of 505 choices changed.**" in found
    assert "-0.242R → -0.242R" in found
    assert "| **All** | 2222 | 0 | 0 | 0 | 0 | 0 | 0 |" in found
    assert "**No changes.**" in found
    for label in (FIX, UNKNOWN, NEW_CHOICES):
        assert f"| {label} |" not in found
    width = None
    for line in found.splitlines():
        cells = line.count("|") if line.startswith("|") else None
        assert width is None or cells is None or cells == width, line
        width = cells


def test_a_change_is_only_explained_if_a_candle_was_excluded(
    first: dict[Key, Logged]
) -> None:
    # B-1h traded fold 5, which includes the October 2024 outage.
    rerun = edited(first, MAIN, expectancy_r=-0.17)
    comparison = compare(first, rerun)
    assert comparison._why(MAIN) == FIX
    assert "-0.242R → -0.170R | +0.072R" in text(comparison)
    quiet = RunComparison(
        first, rerun, list(STRATEGIES.values()), make_folds(),
        [pd.Timestamp("2025-07-01", tz="UTC")], REPORT,
    )  # fmt: skip
    assert quiet._why(MAIN) == UNKNOWN


def test_changed_inputs_or_api_results_are_not_explained(first: dict[Key, Logged]) -> None:
    always = Key(ALWAYS, "B-1h", "always-included coins", "none")
    assert compare(first, edited(first, always, trades=3))._why(always) == UNKNOWN

    rerun = edited(first, MAIN, expectancy_r=-0.17)
    rerun[MAIN] = replace(rerun[MAIN], details={**rerun[MAIN].details, "data": "other"})
    comparison = compare(first, rerun)
    assert not comparison.same_inputs()
    assert comparison._why(MAIN) == UNKNOWN
    assert "**The inputs differ" in text(comparison)


def test_changed_choice_shows_the_training_results_behind_it(
    first: dict[Key, Logged]
) -> None:
    window = "6: 2024-12 to 2025-02"
    variant = Key("walk-forward: training", "B-1h", "immediate-2.5R", "none")
    trades = first[variant].result[window]["trades"]
    rerun = edited(first, variant, **{window: {"trades": trades, "expectancy_r": 0.015}})
    details = rerun[MAIN].details
    chosen = {**details["chosen"], window: "immediate-2.5R"}
    rerun[MAIN] = replace(rerun[MAIN], details={**details, "chosen": chosen})
    rerun = edited(rerun, MAIN, trades=400)

    comparison = compare(first, rerun)
    assert comparison._why(MAIN) == NEW_CHOICES
    random = Key("random-entry baseline", "B-1h", "random entries", "none")
    assert comparison._why(random) == NO_CHANGE
    assert compare(first, edited(rerun, random, threshold=0.5))._why(random) == NEW_CHOICES
    found = text(comparison)
    assert "**1 of 505 choices changed.**" in found
    assert (
        f"| walk-forward | B-1h | none | {window} | no trades → immediate-2.5R | - | "
        f"-0.033R ({trades} trades) → +0.015R ({trades} trades) |"
    ) in found


def test_training_changes_are_counted_by_window_and_saved(first: dict[Key, Logged]) -> None:
    key = Key("walk-forward: training", "A-1h", "ema20-2.5R", "none")
    changed = {"trades": 500, "expectancy_r": 0.25}
    fold_5, fold_10 = "5: 2024-09 to 2024-11", "10: 2025-12 to 2026-02"
    rerun = edited(first, key, **{fold_5: changed, fold_10: changed})
    comparison = compare(first, rerun)
    found = text(comparison)
    assert "| walk-forward | 286 | 2 | 2 | 2 | 0 | 2 | 0 |" in found
    # Fold 5's training has excluded candles, but fold 10's doesn't.
    assert f"| {fold_5} | 2024-03-01 to 2024-09-01 | 6 | 110 | 1 | {FIX} |" in found
    assert f"| {fold_10} | 2025-06-01 to 2025-12-01 | 0 | 286 | 1 | {UNKNOWN} |" in found
    assert "**The 2 largest changes:**" in found

    rows = list(csv.DictReader(io.StringIO(comparison.training_csv())))
    assert len(rows) == 2222
    different = [
        row for row in rows if row["first_expectancy_r"] != row["rerun_expectancy_r"]
    ]
    assert [row["window"] for row in different] == [fold_5, fold_10]


def test_runs_with_different_training_tests_are_an_error(first: dict[Key, Logged]) -> None:
    key = Key("walk-forward: training", "A-1h", "ema20-2.5R", "none")
    rerun = {k: logged for k, logged in first.items() if k != key}
    with pytest.raises(ValueError, match="same training"):
        compare(first, rerun).training_rows()
    shorter = {k: v for k, v in first[key].result.items() if k != "final"}
    rerun = first | {key: replace(first[key], result=shorter)}
    with pytest.raises(ValueError, match="same training"):
        compare(first, rerun).training_rows()


def test_a_random_baseline_in_only_one_run_is_shown(first: dict[Key, Logged]) -> None:
    key = Key("random-entry baseline", "B-1h", "random entries", "none")
    rerun = {k: logged for k, logged in first.items() if k != key}
    assert "| B-1h | +0.004R → - | 697 → - |" in text(compare(first, rerun))
