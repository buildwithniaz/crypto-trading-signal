"""Load the development data, run H2a and H2b once and write their report.

The plan, the H2-only note, the code, the trial log and the inputs are checked
first. The buy-and-hold baselines run next, and must match round 1's corrected
results exactly before either strategy runs.

H1 and H3 aren't run, and their signals are never calculated. Running them later
needs another approved change.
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
from signalbot.research.round2 import PortfolioStudy, Round2, RunInfo, TradeStudy
from signalbot.research.round2_report import (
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

REPORT = PROJECT_ROOT / "docs" / "phase-2-round-2-report.md"
PLAN = PROJECT_ROOT / "docs" / "phase-2-round-2-plan.md"
# The approved plan. It was committed by itself, before any round 2 code.
PLAN_SHA256 = "2b58dd949d8aa4d963ff5b8b30493d207afa08eed1a0d3cf6585a57dbdf56885"
PLAN_COMMIT = "285d99df84d9247d9229ab397a51b6abbc955c71"
# The approved note that limits this run to H2a and H2b.
NOTE = PROJECT_ROOT / "docs" / "phase-2-round-2-h2-run-note.md"
NOTE_SHA256 = "31016361b4972eece65d2e008df45c59e303db6e720d4dcce2cba4391299027a"
NOTE_COMMIT = "dde7cd976915c49b5c6181006872070d16b2eee3"
RUN_NOW = ("H2a", "H2b")
VARIANTS_BEFORE = 176
# The corrected round 1 baselines.
BASELINE_COMMIT = "8af85084410fa8fb172ccc38e2905ccfde371a44"

SURVIVORSHIP = (
    "The watchlists are rebuilt each month using only earlier volume, and include coins that "
    "later faded or were delisted. Some bias can remain: contract types come from today's "
    "records (plus the user's decisions on five contracts), fees and rules are today's, and it "
    "covers only Binance USDT perpetuals. BTC, used as a benchmark, was chosen with hindsight."
)


class PlanChanged(RuntimeError):
    """The plan or the H2-only note isn't the approved one."""


class AlreadyRun(RuntimeError):
    """Round 2 may run only once. A rerun needs the user's approval."""


class BaselinesChanged(RuntimeError):
    """The data, settings or baselines don't match round 1's."""


def check_plan(plan_commit: str, path: Path = PLAN) -> None:
    _check_document("plan", path, plan_commit, PLAN_SHA256, PLAN_COMMIT)


def check_note(note_commit: str, path: Path = NOTE) -> None:
    _check_document("note", path, note_commit, NOTE_SHA256, NOTE_COMMIT)


def _check_document(name: str, path: Path, commit: str, sha256: str, approved: str) -> None:
    content = path.read_bytes().replace(b"\r\n", b"\n")  # Git may change line endings
    if hashlib.sha256(content).hexdigest() != sha256:
        raise PlanChanged(f"{path.name} doesn't match the approved {name}")
    if commit != approved:
        raise PlanChanged(f"the {name} was last changed in {commit}, not {approved}")


def check_log(trials: TrialLog) -> None:
    """The log must be valid, have 176 rule variants and no round 2 runs."""
    started = [entry for entry in trials.entries() if entry["event"] == "started"]
    names = {*SLOW_STRATEGIES, *ROTATIONS}
    if any(
        entry["trial"]["strategy"] in names or "plan" in entry["details"] for entry in started
    ):
        raise AlreadyRun("round 2 has already been run, so a rerun needs the user's approval")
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
) -> Path:
    """Uses only the research login, and only data from before the holdout."""
    if code.uncommitted_changes:
        raise UncommittedCode("commit the code before running real backtests")
    check_plan(plan_commit)
    check_note(note_commit)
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
    # No trade strategies, so no H1 or H3 signals are calculated. H2 doesn't use them.
    data = build_dataset(
        history.candles, history.funding, lists, [],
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
        "note": NOTE_SHA256,
        "note_commit": note_commit,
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
    portfolios = [study.run_rotation(ROTATIONS[name]) for name in RUN_NOW]
    report = build_report(
        study, [], portfolios, holds, code, data_hash, data_end.to_pydatetime(), sources,
        bad_candles, REPORT,
    )  # fmt: skip
    write_report(report, REPORT)
    return REPORT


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
    """Without `trades`, it says that H1 and H3 weren't run, and why."""
    charts = path.parent / f"{path.stem}-charts"
    data, trials = study.data, study.trials
    names = "" if trades else ": H2a and H2b"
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
            "- **The variant count above** also includes test procedures, such as random "
            "entries and buy-and-hold. The next section has the number of rule variants.",
            "",
            *summary(
                trades,
                portfolios,
                holds,
                sharpe(study.btc_hold_returns()),
                VARIANTS_BEFORE,
                rule_variants(trials),
            ),
            *choices_section([*trades, *portfolios]),
            *trade_summary(trades),
            *(
                [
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
