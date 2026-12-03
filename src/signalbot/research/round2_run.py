"""Load the development data, run H1 and H3 once and write their report.

H2a and H2b already had their one run, under the H2-only note, and never run again.
The plan, the H2-only note, the grouped matching document, the code, the trial log
and the inputs are checked first. The buy-and-hold baselines run next, and must
match round 1's corrected results exactly before either strategy runs.

Passing these checks isn't approval: the user must approve the real run.
"""

import hashlib
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from signalbot.config import PROJECT_ROOT, AppConfig
from signalbot.marketdata.history import Excluded
from signalbot.research.buyhold import HoldResult
from signalbot.research.dataset import Dataset, build_dataset
from signalbot.research.dev_report import rule_variants
from signalbot.research.fingerprint import data_fingerprint, settings_fingerprint
from signalbot.research.hold_run import (
    BTC,
    BTC_HOLD,
    UncommittedCode,
    lists_fingerprint,
    load_history,
    run_holds,
)
from signalbot.research.report import Report, StrategyResult, table, write_report
from signalbot.research.resampling import sharpe
from signalbot.research.matched import fold_of
from signalbot.research.round2 import PortfolioStudy, Round2, RunInfo, TradeStudy
from signalbot.research.round2_report import (
    calibration_section,
    choices_section,
    portfolio_sections,
    summary,
    trade_summary,
)
from signalbot.research.run import UNCERTAIN_COINS, UNCERTAIN_LIST, excluded_section
from signalbot.research.trials import TRIAL_LOG, TrialLog
from signalbot.research.walkforward import DEVELOPMENT_END, DEVELOPMENT_START, make_folds
from signalbot.setups.relative_strength import ROTATIONS
from signalbot.setups.slow import SLOW_STRATEGIES
from signalbot.version import CodeVersion

log = logging.getLogger(__name__)

# The H2 run's report. Never replaced.
H2_REPORT = PROJECT_ROOT / "docs" / "phase-2-round-2-report.md"
REPORT = PROJECT_ROOT / "docs" / "phase-2-round-2-h1-h3-report.md"
# Every walk-forward test trade, for describing the run afterwards. It doesn't change results.
TRADES = PROJECT_ROOT / "docs" / "phase-2-round-2-h1-h3-trades.csv"
PLAN = PROJECT_ROOT / "docs" / "phase-2-round-2-plan.md"
# The approved plan. It was committed by itself, before any round 2 code.
PLAN_SHA256 = "2b58dd949d8aa4d963ff5b8b30493d207afa08eed1a0d3cf6585a57dbdf56885"
PLAN_COMMIT = "285d99df84d9247d9229ab397a51b6abbc955c71"
# The approved note that limits this run to H2a and H2b.
NOTE = PROJECT_ROOT / "docs" / "phase-2-round-2-h2-run-note.md"
NOTE_SHA256 = "31016361b4972eece65d2e008df45c59e303db6e720d4dcce2cba4391299027a"
NOTE_COMMIT = "dde7cd976915c49b5c6181006872070d16b2eee3"
# The approved grouped random comparison for H1 and H3.
GROUPING = PROJECT_ROOT / "docs" / "phase-2-round-2-grouped-matching-draft.md"
GROUPING_SHA256 = "ddbd53a0eff44d1dc9a50788696269ee6a7a1727eb15b173997b8e70cfc46ab4"
GROUPING_COMMIT = "8800b9fb60df7f6242ed2e600db5e9ae8c359488"
H2_RUN = ("H2a", "H2b")  # already run once, and never again
H2_RUNS = 22  # the H2 run's logged runs, including both baselines
RUN_NOW = ("H1", "H3")
ROUND_1_VARIANTS = 176  # before round 2
VARIANTS_BEFORE = 184  # 176 from round 1, and 8 from the H2 run
# The corrected round 1 baselines.
BASELINE_COMMIT = "8af85084410fa8fb172ccc38e2905ccfde371a44"

SURVIVORSHIP = (
    "The watchlists are rebuilt each month using only earlier volume, and include coins that "
    "later faded or were delisted. Some bias can remain: contract types come from today's "
    "records (plus the user's decisions on five contracts), fees and rules are today's, and it "
    "covers only Binance USDT perpetuals. BTC, used as a benchmark, was chosen with hindsight."
)


class PlanChanged(RuntimeError):
    """The plan, the H2-only note or the grouped matching document isn't the approved one."""


class AlreadyRun(RuntimeError):
    """Round 2 may run only once. A rerun needs the user's approval."""


class BaselinesChanged(RuntimeError):
    """The data, settings or baselines don't match round 1's."""


def check_plan(plan_commit: str, path: Path = PLAN) -> None:
    _check_document("plan", path, plan_commit, PLAN_SHA256, PLAN_COMMIT)


def check_note(note_commit: str, path: Path = NOTE) -> None:
    _check_document("note", path, note_commit, NOTE_SHA256, NOTE_COMMIT)


def check_grouping(grouping_commit: str, path: Path = GROUPING) -> None:
    _check_document(
        "grouped matching document", path, grouping_commit, GROUPING_SHA256, GROUPING_COMMIT
    )


def _check_document(name: str, path: Path, commit: str, sha256: str, approved: str) -> None:
    content = path.read_bytes().replace(b"\r\n", b"\n")  # Git may change line endings
    if hashlib.sha256(content).hexdigest() != sha256:
        raise PlanChanged(f"{path.name} doesn't match the approved {name}")
    if commit != approved:
        raise PlanChanged(f"the {name} was last changed in {commit}, not {approved}")


def check_log(trials: TrialLog) -> None:
    """The log must be valid, with 184 rule variants. Its only round 2 runs are the H2 run's.

    That run must be complete, with every run finished. Any other round 2 run, even a
    failed one, means H1 and H3 have already started, so a rerun needs approval.
    """
    entries = trials.entries()
    started = [entry for entry in entries if entry["event"] == "started"]
    names = {*SLOW_STRATEGIES, *ROTATIONS}
    round_2 = [
        entry
        for entry in started
        if entry["trial"]["strategy"] in names or "plan" in entry["details"]
    ]
    h2 = [
        entry
        for entry in round_2
        if entry["details"].get("note") == NOTE_SHA256
        and entry["trial"]["strategy"] in {*H2_RUN, "buy-and-hold"}
        and "grouping" not in entry["details"]
    ]
    if len(round_2) != len(h2):
        raise AlreadyRun("H1 and H3 have already been run, so a rerun needs the user's approval")
    finished = {entry["run"] for entry in entries if entry["event"] == "finished"}
    if len(h2) != H2_RUNS or any(entry["run"] not in finished for entry in h2):
        raise AlreadyRun(f"the log doesn't have the complete H2 run ({H2_RUNS} finished runs)")
    if (found := rule_variants(trials)) != VARIANTS_BEFORE:
        raise AlreadyRun(f"the log has {found} rule variants, not {VARIANTS_BEFORE}")


def reference_holds(trials: TrialLog) -> tuple[dict[str, Any], dict[str, Any]]:
    """The corrected baselines' inputs, and their results by name."""
    entries = trials.entries()
    started = {
        entry["run"]: entry
        for entry in entries
        if entry["event"] == "started"
        and entry["details"].get("commit") == BASELINE_COMMIT
        and entry["trial"]["strategy"] == "buy-and-hold"
    }
    results = {
        started[entry["run"]]["details"]["purpose"].removeprefix("buy-and-hold: "): entry["result"]
        for entry in entries
        if entry["event"] == "finished" and entry["run"] in started
    }
    if len(started) != 2 or len(results) != 2:
        raise BaselinesChanged("the corrected baselines aren't in the log")
    inputs = [
        {
            **{key: entry["details"][key] for key in ("data", "watchlists", "data_until")},
            "settings": entry["trial"]["settings"],
        }
        for entry in started.values()
    ]
    if inputs[0] != inputs[1]:
        raise BaselinesChanged("the corrected baselines didn't use the same inputs")
    return inputs[0], results


def check_holds(
    holds: Mapping[str, HoldResult], expected: Mapping[str, Mapping[str, Any]]
) -> None:
    """Every logged value must match exactly."""
    if set(holds) != set(expected):
        raise BaselinesChanged("different baselines were run")
    for name, hold in holds.items():
        for key, value in expected[name].items():
            if getattr(hold, key) != value:
                raise BaselinesChanged(
                    f"{name}: {key} is {getattr(hold, key)}, but round 1 had {value}"
                )


def develop_round_2(
    engine,  # noqa: ANN001
    config: AppConfig,
    code: CodeVersion,
    plan_commit: str,
    note_commit: str,
    grouping_commit: str,
) -> Path:
    """Uses only the research login, and only data from before the holdout."""
    if code.uncommitted_changes:
        raise UncommittedCode("commit the code before running real backtests")
    check_plan(plan_commit)
    check_note(note_commit)
    check_grouping(grouping_commit)
    trials = TrialLog(TRIAL_LOG)
    check_log(trials)
    expected_inputs, expected_holds = reference_holds(trials)

    history = load_history(engine)
    data_hash = data_fingerprint(history.candles, history.funding)
    settings = settings_fingerprint(config.backtest, config.regime)
    inputs = {
        "data": data_hash,
        "watchlists": lists_fingerprint(history.lists),
        "data_until": history.end.isoformat(),
    }
    if {**inputs, "settings": settings} != expected_inputs:
        raise BaselinesChanged("the data, watchlists or settings don't match round 1")
    lists, bad_candles, sources = history.lists, history.bad_candles, history.sources()
    data = build_dataset(
        history.candles, history.funding, lists, list(SLOW_STRATEGIES.values()),
        start=DEVELOPMENT_START, end=DEVELOPMENT_END, btc=BTC,
        block_alt_longs=config.regime.block_alt_longs_in_btc_downtrend,
    )  # fmt: skip
    data_end = history.end
    del history

    details = {
        "round": 2,
        "commit": code.commit,
        "plan": PLAN_SHA256,
        "plan_commit": plan_commit,
        "grouping": GROUPING_SHA256,
        "grouping_commit": grouping_commit,
        **inputs,
    }
    info = RunInfo(code.rules, settings, details)
    folds = make_folds()
    holds = run_holds(
        data.markets, lists, config.backtest, folds[0].test.start, folds[-1].test.end,
        trials,
        rules=code.rules, settings=settings, details=details,
    )  # fmt: skip
    check_holds(holds, expected_holds)

    study = Round2(data, lists, config.backtest, trials, info, BTC, holds[BTC_HOLD])
    trades = [study.run_trades(SLOW_STRATEGIES[name]) for name in RUN_NOW]
    report = build_report(
        study, trades, [], holds, code, data_hash, data_end.to_pydatetime(), sources,
        bad_candles, REPORT,
    )  # fmt: skip
    write_report(report, REPORT)
    write_trades(trades, study.folds, TRADES)
    return REPORT


def write_trades(studies: Sequence[TradeStudy], folds: Sequence, path: Path) -> None:
    """Each strategy's walk-forward test trades, one per line, in time order."""
    rows = []
    for study in studies:
        for trade in study.main.result.trades:
            rows.append(
                {
                    "strategy": study.name,
                    "symbol": trade.entry.symbol,
                    "direction": "long" if trade.entry.direction > 0 else "short",
                    "fold": fold_of(trade, folds).name,
                    "signal_time": trade.entry.signal_time.isoformat(),
                    "entry_time": trade.entry_time.isoformat(),
                    "exit_time": trade.exit_time.isoformat(),
                    "exit_reason": trade.exit_reason,
                    "gross_r": repr(trade.gross_r),
                    "net_r": repr(trade.r),
                }
            )
    rows.sort(key=lambda row: (row["strategy"], row["signal_time"], row["symbol"]))
    columns = ["strategy", "symbol", "direction", "fold", "signal_time", "entry_time",
               "exit_time", "exit_reason", "gross_r", "net_r"]  # fmt: skip
    lines = [",".join(columns), *(",".join(str(row[c]) for c in columns) for row in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def build_report(
    study: Round2,
    trades: Sequence[TradeStudy],
    portfolios: Sequence[PortfolioStudy],
    holds: Mapping[str, HoldResult],
    code: CodeVersion,
    data_hash: str,
    data_end: datetime,
    sources: Sequence,
    bad_candles: Excluded,
    path: Path,
) -> Report:
    """Without `trades` or `portfolios`, it says which strategies weren't run, and why."""
    charts = path.parent / f"{path.stem}-charts"
    data, trials = study.data, study.trials
    names = ": H2a and H2b" if not trades else ": H1 and H3" if not portfolios else ""
    return Report(
        title=f"Phase 2, round 2 development report{names}",
        purpose="Round 2 walk-forward tests, before the holdout. Development results only.",
        generated=datetime.now(UTC),
        data_as_of=data_end,
        code=code,
        settings=study.info.settings,
        data=data_hash,
        sources=sources,
        survivorship=SURVIVORSHIP,
        trials=trials.counts(),
        strategies=[
            StrategyResult(
                name=item.name,
                variant="walk-forward",
                result=item.main.result,
                markets=data.markets,
                config=study.config,
                period=item.main.period,
                folds={choice.fold.name: choice.fold.test for choice in item.choices},
            )
            for item in trades
        ],
        period=study.period,
        warnings=_warnings(data, bad_candles),
        summary=[
            f"- **Approved plan:** [{PLAN.name}]({PLAN.name}), commit `{PLAN_COMMIT[:12]}`, "
            f"SHA-256 `{PLAN_SHA256[:12]}`. It was committed by itself, before any round 2 code.",
            *(
                []
                if trades
                else [
                    f"- **Approved H2-only note:** [{NOTE.name}]({NOTE.name}), commit "
                    f"`{NOTE_COMMIT[:12]}`, SHA-256 `{NOTE_SHA256[:12]}`. It was committed by "
                    "itself, before its code changes and before any round 2 strategy ran on "
                    "real data."
                ]
            ),
            *(
                []
                if portfolios
                else [
                    f"- **Approved grouped random comparison:** [{GROUPING.name}]"
                    f"({GROUPING.name}), commit `{GROUPING_COMMIT[:12]}`, SHA-256 "
                    f"`{GROUPING_SHA256[:12]}`. Its decisions were committed by themselves, "
                    "before the H2 run and before any of its code."
                ]
            ),
            "- **The variant count above** also includes test procedures, such as random "
            "entries and buy-and-hold. The next section has the number of rule variants.",
            "",
            *summary(
                trades,
                portfolios,
                holds,
                sharpe(study.btc_hold_returns()),
                ROUND_1_VARIANTS,
                rule_variants(trials),
            ),
            *choices_section([*trades, *portfolios]),
            *(calibration_section() if trades else []),
            *trade_summary(trades),
            *(
                [
                    "> **The 95% ranges for H1 and H3 resample whole weeks, as in round 1.** "
                    "They aren't the bootstrap used in the pass rules.",
                    "",
                ]
                if trades and not portfolios
                else [
                    "> **The \"Results\" and \"Signal frequency\" sections below cover only H1 and "
                    "H3.** H2a and H2b hold portfolios, so they don't have separate trades. Their "
                    "sections come after H3's. The 95% ranges for H1 and H3 resample whole "
                    "weeks, as in round 1. They aren't the bootstrap used in the pass rules.",
                    "",
                ]
                if trades
                else [
                    "> **There are no trades per week,** because H2a and H2b hold portfolios. "
                    "Their rebalances and orders per week are below. An order isn't a trade: "
                    "it opens, changes or closes a position.",
                    "",
                ]
            ),
        ],
        sections=[
            *portfolio_sections(portfolios, data, study.btc, charts),
            *_uncertain_list(trades, portfolios, data),
            *excluded_section(bad_candles, always_included=False),
            "## Other fingerprints",
            "",
            f"- **Watchlists:** `{str(study.info.details['watchlists'])[:12]}`",
            f"- **Plan:** `{PLAN_SHA256}`",
            *([] if trades else [f"- **H2-only note:** `{NOTE_SHA256}`"]),
            *([] if portfolios else [f"- **Grouped matching:** `{GROUPING_SHA256}`"]),
            "",
        ],
    )


def _warnings(data: Dataset, excluded: Excluded) -> list[str]:
    count = sum(len(times) for times in excluded.values())
    found = [
        f"**Some archive candles are unreliable.** {count} excluded entries count as missing. "
        "The full list is near the end.",
        "**Slippage isn't calibrated,** because there's no order-book data. Today's fees "
        "(0.05% taker) are applied to every year.",
        "**H2b's shorts have no stops, and exchange liquidations aren't modelled.** Its real "
        "risk could be higher than these results show.",
    ]
    gaps = sorted(name for name, market in data.markets.items() if market.funding_gaps)
    if gaps:
        names = ", ".join(name.removesuffix("USDT") for name in gaps)
        found.append(
            f"**Funding gaps aren't filled.** They affect these coins: {names}. A position held "
            "during a gap pays a cautious extra cost and is flagged."
        )
    return found


def _uncertain_list(
    trades: Sequence[TradeStudy], portfolios: Sequence[PortfolioStudy], data: Dataset
) -> list[str]:
    """How often the uncertain entry in the December 2023 list was used."""

    def in_month(time: date) -> bool:
        return (time.year, time.month) == UNCERTAIN_LIST

    rows = []
    for coin in UNCERTAIN_COINS:
        label = coin.removesuffix("USDT")
        for study in trades:
            count = sum(
                t.entry.symbol == coin and in_month(t.entry.signal_time)
                for t in study.main.result.trades
            )
            rows.append([study.name, label, f"{count} trades"])
        for item in portfolios:
            count = sum(
                coin in decision.weights and in_month(data.times[decision.row])
                for run in item.main.folds
                for decision in run.decisions
            )
            rows.append([item.name, label, f"{count} rebalances"])
    return [
        "## December 2023 list: DOT or SUI",
        "",
        "Archive and API volumes differ on a few days. Using API volume would swap DOT and "
        "SUI at the bottom of this list. The saved list was kept, as in round 1. This shows "
        "how often each coin was used that month. A coin that isn't on the saved list is "
        "never used, so this doesn't show the results it could have had.",
        "",
        *table(["Strategy", "Coin", "Used"], rows),
    ]
