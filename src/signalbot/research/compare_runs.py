"""Compare the first (invalid) development run with the rerun.

Every number comes from the trial log. The one exception is how many folds were
positive in the first run. That isn't in the log, so it's read from its report.
"""

import csv
import io
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from signalbot.research.metrics import Metrics
from signalbot.research.promotion import Check, development_checks
from signalbot.research.report import table
from signalbot.research.walkforward import (
    Fold,
    TrainScore,
    choose,
    final_training,
)
from signalbot.setups.base import Strategy

FIRST_COMMIT = "d1efd24"
FIRST_REPORT = "phase-2-development-report-run1-invalid.md"
# A later repeat of one test, to explain an equity drop. It isn't part of the run.
REPLAY = "diagnostic replay"
TRAINING = ": training"
ALWAYS = "always-included coins"
MAIN_TESTS = (
    "walk-forward test", "entry 15 minutes later", "2x slippage", "3x slippage",
    "without portfolio limits",
)  # fmt: skip
LARGEST = 15

NO_CHANGE = "No change"
NEW_CHOICES = "Different chosen variants"
FIX = "Consistent with the slippage fix"
UNKNOWN = "**Not known**"


@dataclass(frozen=True, order=True)
class Key:
    purpose: str
    strategy: str
    variant: str
    filters: str


@dataclass(frozen=True)
class Logged:
    settings: str
    details: Mapping[str, Any]
    result: Mapping[str, Any]


Run = Mapping[Key, Logged]


def load_run(entries: Iterable[Mapping[str, Any]], commit: str) -> dict[Key, Logged]:
    """One run's finished tests, without replays. Anything unclear is an error."""
    entries = list(entries)
    results = {e["run"]: e["result"] for e in entries if e["event"] == "finished"}
    found: dict[Key, Logged] = {}
    for entry in entries:
        if entry["event"] != "started":
            continue
        trial, details = entry["trial"], entry["details"]
        if not details["commit"].startswith(commit) or details["purpose"].startswith(REPLAY):
            continue
        key = Key(details["purpose"], trial["strategy"], trial["variant"], trial["filters"])
        if key in found:
            raise ValueError(f"{key} is in the log twice for {commit}")
        if entry["run"] not in results:
            raise ValueError(f"{key} didn't finish for {commit}")
        found[key] = Logged(trial["settings"], details, results[entry["run"]])
    if not found:
        raise ValueError(f"no runs in the log for {commit}")
    return found


def positive_folds(report: str) -> dict[str, tuple[int, int]]:
    """Each strategy's positive folds and total folds, from a report's promotion table."""
    names: list[str] = []
    for line in report.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells[0] == "Test":
            names = cells[1:]
        elif cells[0].startswith("Positive in at least") and names:
            counts = [re.search(r"(\d+) of (\d+)$", cell) for cell in cells[1:]]
            if len(counts) == len(names) and all(counts):
                return {
                    name: (int(count[1]), int(count[2]))
                    for name, count in zip(names, counts, strict=True)
                    if count
                }
    raise ValueError("the report has no readable row for positive folds")


class RunComparison:
    def __init__(
        self,
        first: Run,
        rerun: Run,
        strategies: Sequence[Strategy],
        folds: Sequence[Fold],
        excluded: Iterable[pd.Timestamp],
        first_report: str,
    ) -> None:
        self.first = first
        self.rerun = rerun
        self.strategies = strategies
        self.folds = {fold.name: fold for fold in folds}
        self.windows = {fold.name: fold.train for fold in folds} | {"final": final_training()}
        self.excluded = sorted(set(excluded))
        self.first_report = first_report

    # --- the whole comparison --------------------------------------------------------

    def sections(self, rerun_checks: Mapping[str, Sequence[Check]]) -> list[str]:
        return [
            "## Comparing the two runs",
            "",
            "Each pair of values shows the **first run (invalid) first, then the rerun**. "
            "Both come from the trial log, without the later replay.",
            "",
            *self._inputs(),
            *self._causes(),
            *self._promotion(rerun_checks),
            *self._choices(),
            *self._results("Main tests", lambda key: key.purpose in MAIN_TESTS),
            *self._random(),
            *self._results(
                "Funding and OI filters",
                lambda key: key.purpose.startswith("comparison") and not _is_training(key),
            ),
            *self._results("Always-included coins", lambda key: key.purpose == ALWAYS),
            *self._training(),
        ]

    # --- inputs ----------------------------------------------------------------------

    def _input_values(self, run: Run) -> dict[str, set[str]]:
        normal = [logged for key, logged in run.items() if key.purpose != ALWAYS]
        always = [logged for key, logged in run.items() if key.purpose == ALWAYS]
        return {
            "Settings": {logged.settings for logged in run.values()},
            "Candles and funding": {logged.details["data"] for logged in normal},
            "API candles and funding (always-included coins)": {
                logged.details["data"] for logged in always
            },
            "Open interest": {logged.details["oi_data"] for logged in run.values()},
            "Watchlists": {logged.details["watchlists"] for logged in run.values()},
            "Data until": {logged.details["data_until"] for logged in run.values()},
        }

    def same_inputs(self) -> bool:
        first, rerun = self._input_values(self.first), self._input_values(self.rerun)
        return first == rerun and all(len(values) == 1 for values in first.values())

    def _inputs(self) -> list[str]:
        first, rerun = self._input_values(self.first), self._input_values(self.rerun)

        def short(values: set[str]) -> str:
            return ", ".join(f"`{value[:16]}`" for value in sorted(values)) or "none"

        rows = [
            [
                name,
                short(first[name]),
                short(rerun[name]),
                "Yes" if first[name] == rerun[name] and len(first[name]) == 1 else "**No**",
            ]
            for name in first
        ]
        rows.append(["Finished tests", str(len(self.first)), str(len(self.rerun)), "-"])
        return [
            "### Inputs",
            "",
            *table(["Input", "First run", "Rerun", "Same?"], rows),
        ]

    def _causes(self) -> list[str]:
        if not self.same_inputs():
            return ["> **The inputs differ, so the causes of these changes aren't known.**", ""]
        return [
            "### What could cause a change",
            "",
            "The inputs are the same. Only three things in the code changed: the slippage fix, "
            "the buy-and-hold fix, and the reports and their extra numbers. Saved hashes show "
            "that backtests on made-up data **without** missing candles still give identical "
            "results. Buy-and-hold is separate from the strategies. So the slippage fix is the "
            "only known cause of these changes. It can work in two ways:",
            "",
            "- **Directly:** an exit on the first candle after a missing one gets normal "
            "slippage. Entries there are refused in both runs.",
            "- **Indirectly:** that result changes later equity and position sizes, and which "
            "trades fit within the limits. It can also change which variant is chosen. Random "
            "entries copy the strategy's trades, so they can change as well.",
            "",
            f'"{FIX}" means that the same variants were used, and at least one candle was '
            "excluded during those dates. It isn't proof, because the log doesn't have individual "
            f'trades. "{UNKNOWN}" means that neither explanation fits.',
            "",
        ]

    def _has_excluded(self, periods: Iterable[Any]) -> bool:
        return any(p.start <= time < p.end for p in periods for time in self.excluded)

    # --- choices ---------------------------------------------------------------------

    def _chosen(self, run: Run, key: Key) -> dict[str, str | None]:
        """Each fold's choice. Always-included coins use the main test's choices."""
        if key.purpose in (ALWAYS, "random-entry baseline"):
            main = Key("walk-forward test", key.strategy, "walk-forward selection", "none")
            chosen = dict(run[main].details["chosen"])
            if key.purpose == ALWAYS:
                first = pd.Timestamp("2025-06-01", tz="UTC")
                chosen = {n: c for n, c in chosen.items() if self.folds[n].test.start >= first}
            return chosen
        return dict(run[key].details["chosen"])

    def _why(self, key: Key) -> str:
        first, rerun = self.first.get(key), self.rerun.get(key)
        if first is None or rerun is None:
            return NEW_CHOICES if self._choices_differ(key) else UNKNOWN
        # New diagnostic values are only in the rerun, so compare what both have.
        if all(first.result[name] == rerun.result.get(name) for name in first.result):
            return NO_CHANGE
        if not self.same_inputs():
            return UNKNOWN
        if self._choices_differ(key):
            return NEW_CHOICES
        traded = [
            self.folds[name].test for name, chosen in self._chosen(self.rerun, key).items()
            if chosen
        ]  # fmt: skip
        # These coins use API candles, so the excluded archive candles don't apply.
        if key.purpose != ALWAYS and self._has_excluded(traded):
            return FIX
        return UNKNOWN

    def _choices_differ(self, key: Key) -> bool:
        return self._chosen(self.first, key) != self._chosen(self.rerun, key)

    def _scores(self, run: Run, strategy: Strategy, purpose: str, filters: str, window: str):  # noqa: ANN202
        scores = []
        for variant in strategy.variants:
            result = run[Key(purpose + TRAINING, strategy.name, variant.name, filters)].result
            values = result[window]
            scores.append(TrainScore(variant.name, values["trades"], values["expectancy_r"]))
        return scores

    def _final(self, run: Run, strategy: Strategy) -> str | None:
        """The log has the final scores, but not the choice, so choose again."""
        chosen = choose(strategy, self._scores(run, strategy, "walk-forward", "none", "final"))
        return chosen.name if chosen else None

    def _choices(self) -> list[str]:
        rows = []
        for window in self.folds:
            cells = []
            for strategy in self.strategies:
                key = Key("walk-forward test", strategy.name, "walk-forward selection", "none")
                cells.append(
                    _pair(
                        _choice(self._chosen(self.first, key)[window]),
                        _choice(self._chosen(self.rerun, key)[window]),
                    )
                )
            rows.append([window, *cells])
        finals = [
            _pair(_choice(self._final(self.first, s)), _choice(self._final(self.rerun, s)))
            for s in self.strategies
        ]
        rows.append(["**Final (not traded)**", *finals])
        changes, total = self._choice_changes()
        lines = [
            "### Chosen variants",
            "",
            "Final choices aren't in the log, so they're worked out again from the logged "
            "scores with the same rule.",
            "",
            *table(["Test period", *(s.name for s in self.strategies)], rows),
            f"**{len(changes)} of {total} choices changed.** This counts the main choices, the "
            "final choices, and every filter comparison.",
            "",
        ]
        if changes:
            lines += [
                "The training results show why each choice changed. A variant needs a result "
                "above 0 and at least 30 trades, and the highest result wins.",
                "",
                *table(
                    [
                        "Test", "Strategy", "Filter", "Period", "Choice",
                        "First choice's training result", "New choice's training result",
                    ],  # fmt: skip
                    changes,
                ),
            ]
        return lines

    def _choice_changes(self) -> tuple[list[list[str]], int]:
        rows: list[list[str]] = []
        total = 0
        by_name = {strategy.name: strategy for strategy in self.strategies}
        items: list[tuple[str, str, str, str, str | None, str | None]] = []
        for key in self.first:
            is_main = key.purpose == "walk-forward test"
            if not is_main and (not key.purpose.startswith("comparison") or _is_training(key)):
                continue
            purpose = "walk-forward" if is_main else key.purpose
            before, after = self._chosen(self.first, key), self._chosen(self.rerun, key)
            for window in before:
                items.append(
                    (purpose, key.strategy, key.filters, window, before[window], after[window])
                )
        for strategy in self.strategies:
            items.append(
                ("walk-forward", strategy.name, "none", "final",
                 self._final(self.first, strategy), self._final(self.rerun, strategy))
            )  # fmt: skip
        for purpose, name, filters, window, old, new in items:
            total += 1
            if old == new:
                continue

            def training(variant: str | None) -> str:
                if variant is None:
                    return "-"
                pair = []
                for run in (self.first, self.rerun):  # noqa: B023
                    scores = self._scores(run, by_name[name], purpose, filters, window)  # noqa: B023
                    score = next(s for s in scores if s.variant == variant)
                    pair.append(f"{_r(score.expectancy_r)} ({score.trades} trades)")
                return _pair(*pair)

            rows.append(
                [purpose, name, filters, window, _pair(_choice(old), _choice(new)),
                 training(old), training(new)]
            )  # fmt: skip
        return rows, total

    # --- results ---------------------------------------------------------------------

    def _results(self, title: str, wanted) -> list[str]:  # noqa: ANN001
        keys = [key for key in dict.fromkeys([*self.first, *self.rerun]) if wanted(key)]
        rows = []
        for key in keys:
            first = self.first[key].result if key in self.first else {}
            rerun = self.rerun[key].result if key in self.rerun else {}
            old, new = first.get("expectancy_r"), rerun.get("expectancy_r")
            change = "-" if old is None or new is None else _r(new - old)
            rows.append(
                [
                    key.strategy,
                    key.purpose.removeprefix("comparison: "),
                    key.filters,
                    _pair(_count(first), _count(rerun)),
                    _pair(_r(old), _r(new)),
                    change,
                    _pair(_factor(first), _factor(rerun)),
                    _pair(_drawdown(first), _drawdown(rerun)),
                    self._why(key),
                ]
            )
        return [
            f"### {title}",
            "",
            *table(
                ["Strategy", "Test", "Filter", "Trades", "Expectancy", "Change",
                 "Profit factor", "Max drawdown", "Why"],
                rows,
            ),
            *(
                ["*The log doesn't save profit factor or drawdown for these coins.*", ""]
                if title == "Always-included coins"
                else []
            ),
        ]  # fmt: skip

    def _random(self) -> list[str]:
        rows = []
        for strategy in self.strategies:
            key = Key("random-entry baseline", strategy.name, "random entries", "none")
            found = [run[key].result if key in run else {} for run in (self.first, self.rerun)]
            thresholds = [_r(result.get("threshold")) for result in found]
            unmatched = [str(result.get("unmatched", "-")) for result in found]
            why = self._why(key) if any(found) else "No trades to compare with"
            rows.append([strategy.name, _pair(*thresholds), _pair(*unmatched), why])
        return [
            "### Random entries",
            "",
            "No test trades means no random entries.",
            "",
            *table(
                ["Strategy", "95th percentile", "Simulations with a different trade count",
                 "Why"],
                rows,
            ),
        ]  # fmt: skip

    # --- promotion ---------------------------------------------------------------------

    def first_checks(self, strategy: Strategy) -> list[Check]:
        """Apply the promotion rules to the first run's results."""
        name = strategy.name
        main, delayed = (
            self.first[Key(purpose, name, "walk-forward selection", "none")].result
            for purpose in ("walk-forward test", "entry 15 minutes later")
        )
        random = Key("random-entry baseline", name, "random entries", "none")
        threshold = self.first[random].result["threshold"] if random in self.first else None
        positive, total = positive_folds(self.first_report)[name]
        # Only whether each fold was positive matters, not by how much.
        folds = [_metrics({"trades": 1, "expectancy_r": 1.0})] * positive
        folds += [_metrics({"trades": 0})] * (total - positive)
        return development_checks(
            _metrics(main), folds, threshold, _metrics(delayed), self._final(self.first, strategy)
        )

    def _promotion(self, rerun_checks: Mapping[str, Sequence[Check]]) -> list[str]:
        before = {s.name: self.first_checks(s) for s in self.strategies}
        decisions = []
        for strategy in self.strategies:
            pair = [
                "Passed" if all(check.passed for check in checks) else "Rejected"
                for checks in (before[strategy.name], rerun_checks[strategy.name])
            ]
            decisions.append(_pair(*pair))
        rows = [["**Decision**", *decisions]]
        for index, check in enumerate(before[self.strategies[0].name]):
            cells = [
                _pair(
                    _check(before[strategy.name][index]),
                    _check(rerun_checks[strategy.name][index]),
                )
                for strategy in self.strategies
            ]
            rows.append([check.name, *cells])
        return [
            "### Promotion decisions",
            "",
            "The log doesn't include decisions. The first run's are worked out again from its "
            "logged results with the same rules. **How many of its folds were positive isn't "
            f"in the log either, so that comes from [its report]({FIRST_REPORT}).** The "
            "first run's decisions were never valid.",
            "",
            *table(["Test", *(s.name for s in self.strategies)], rows),
        ]

    # --- training scores -----------------------------------------------------------------

    def training_rows(self) -> list[dict[str, Any]]:
        """Every training score in both runs."""
        first = {key: run for key, run in self.first.items() if _is_training(key)}
        rerun = {key: run for key, run in self.rerun.items() if _is_training(key)}
        if first.keys() != rerun.keys():
            raise ValueError("the runs don't have the same training scores")
        rows = []
        for key, logged in first.items():
            if logged.result.keys() != rerun[key].result.keys():
                raise ValueError(f"{key} doesn't have the same training windows in both runs")
            # Use time order. The log sorts names as text, so 10 comes before 2.
            for window in (name for name in self.windows if name in logged.result):
                old, new = logged.result[window], rerun[key].result[window]
                values = old["expectancy_r"], new["expectancy_r"]
                rows.append(
                    {
                        "test": key.purpose.removesuffix(TRAINING),
                        "strategy": key.strategy,
                        "variant": key.variant,
                        "filter": key.filters,
                        "window": window,
                        "first_trades": old["trades"],
                        "rerun_trades": new["trades"],
                        "first_expectancy_r": values[0],
                        "rerun_expectancy_r": values[1],
                        "change_r": None if None in values else values[1] - values[0],
                    }
                )
        return rows

    def training_csv(self) -> str:
        rows = self.training_rows()
        text = io.StringIO()
        writer = csv.DictWriter(text, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        return text.getvalue()

    def _training(self) -> list[str]:
        rows = self.training_rows()
        changed = [row for row in rows if _changed(row)]
        by_test = []
        for test in dict.fromkeys(row["test"] for row in rows):
            found = [row for row in rows if row["test"] == test]
            by_test.append([test, *_training_counts(found)])
        by_test.append(["**All**", *_training_counts(rows)])

        by_window = []
        for name, period in self.windows.items():
            found = [row for row in rows if row["window"] == name]
            count = sum(period.start <= time < period.end for time in self.excluded)
            changes = sum(_changed(row) for row in found)
            fits = changes == 0 or (count > 0 and self.same_inputs())
            by_window.append(
                [
                    name,
                    f"{period.start:%Y-%m-%d} to {period.end:%Y-%m-%d}",
                    str(count),
                    str(len(found)),
                    str(changes),
                    (NO_CHANGE if changes == 0 else FIX) if fits else UNKNOWN,
                ]
            )
        largest = sorted(
            (row for row in changed if row["change_r"] is not None),
            key=lambda row: -abs(row["change_r"]),
        )[:LARGEST]
        return [
            "### Training scores",
            "",
            "These are training results, not evidence of an edge. Windows overlap, and "
            "comparisons without a filter can repeat the main scores. Any difference counts as "
            "a change, however small. Every score is in "
            "[a separate file](phase-2-development-report-training-scores.csv).",
            "",
            *table(
                ["Test", "Scores", "Changed", "Trade count changed", "Higher", "Lower",
                 "Now above 0", "No longer above 0"],
                by_test,
            ),
            "**Changes in each training window,** across every test. Windows include their "
            "start but not their end:",
            "",
            *table(
                ["Test period", "Training dates", "Times with an excluded candle", "Scores",
                 "Changed", "Why"],
                by_window,
            ),
            f"**The {len(largest)} largest changes:**" if largest else "**No changes.**",
            "",
            *([] if not largest else table(
                ["Test", "Strategy", "Variant", "Filter", "Period", "Trades", "Expectancy",
                 "Change"],
                [
                    [
                        row["test"], row["strategy"], row["variant"], row["filter"],
                        row["window"],
                        _pair(str(row["first_trades"]), str(row["rerun_trades"])),
                        _pair(_r(row["first_expectancy_r"]), _r(row["rerun_expectancy_r"])),
                        _r(row["change_r"]),
                    ]
                    for row in largest
                ],
            )),
        ]  # fmt: skip


def _is_training(key: Key) -> bool:
    return key.purpose.endswith(TRAINING)


def _changed(row: Mapping[str, Any]) -> bool:
    return (row["first_trades"], row["first_expectancy_r"]) != (
        row["rerun_trades"], row["rerun_expectancy_r"],
    )  # fmt: skip


def _training_counts(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    changes = [row["change_r"] or 0.0 for row in rows]
    before = [(row["first_expectancy_r"] or 0.0) > 0 for row in rows]
    after = [(row["rerun_expectancy_r"] or 0.0) > 0 for row in rows]
    counts = [
        len(rows),
        sum(_changed(row) for row in rows),
        sum(row["first_trades"] != row["rerun_trades"] for row in rows),
        sum(change > 0 for change in changes),
        sum(change < 0 for change in changes),
        sum(new and not old for old, new in zip(before, after, strict=True)),
        sum(old and not new for old, new in zip(before, after, strict=True)),
    ]
    return [str(count) for count in counts]


def _metrics(result: Mapping[str, Any]) -> Metrics:
    """Only the logged values, which are all that the promotion rules use."""
    return Metrics(
        trades=result["trades"], trades_per_week=0.0, win_rate=None, average_gross_r=None,
        expectancy_r=result.get("expectancy_r"), expectancy_percent=None,
        profit_factor=result.get("profit_factor"), max_drawdown=result.get("max_drawdown"),
        longest_losing_streak=0, exposure=0.0, slippage_r=None, fees_r=None, funding_r=None,
        interval=None,
    )  # fmt: skip


def _pair(first: str, rerun: str) -> str:
    return f"{first} → {rerun}"


def _choice(name: str | None) -> str:
    return name or "no trades"


def _check(check: Check) -> str:
    return f"{'Pass' if check.passed else 'Fail'} ({check.detail})"


def _r(value: float | None) -> str:
    return "-" if value is None else f"{value:+.3f}R"


def _count(result: Mapping[str, Any]) -> str:
    return str(result.get("trades", "-"))


def _factor(result: Mapping[str, Any]) -> str:
    value = result.get("profit_factor")
    return "-" if value is None else f"{value:.2f}"


def _drawdown(result: Mapping[str, Any]) -> str:
    value = result.get("max_drawdown")
    return "-" if value is None else f"{100 * value:.1f}%"
