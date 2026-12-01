"""Promotion records: proof that a setup passed its tests.

A passing record needs all of these:

1. Every development check passed.
2. EITHER the holdout passed, OR paper trading passed. Paper trading only
   counts if the holdout can't confirm the setup, because there are too few
   trades or it's a portfolio. A failed holdout rules the setup out. The user
   must approve the paper trading rules before it starts.
3. The user approved the result.

Development alone is never enough. The bot only reads records. It never
creates or changes them.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from signalbot.config import PROJECT_ROOT

PROMOTIONS = PROJECT_ROOT / "config" / "promotions"

Fingerprint = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


@dataclass(frozen=True)
class RuleSet:
    """The checks a record must include. Adding a rule set needs the user's approval."""

    kind: str  # the kind of signal it can be used for
    development: frozenset[str]
    holdout: frozenset[str]  # empty if the holdout can't be used


# Paper trading sets its own limits, but its plan must cover each of these.
PAPER_CHECKS = frozenset({"sample", "result", "drawdown"})

# Round 2 adds its own rule sets when it's merged. Until then, a record that
# names them never passes.
RULE_SETS: Mapping[str, RuleSet] = {
    "round-1": RuleSet(
        kind="single",
        development=frozenset(
            {
                "expectancy",
                "profit_factor",
                "trades",
                "positive_folds",
                "random_entries",
                "delayed_entry",
                "final_variant",
            }
        ),
        holdout=frozenset({"expectancy", "profit_factor", "trades"}),
    ),
}


class _Part(BaseModel):
    # Strict, so text such as "false" or a number is never read as a pass.
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Document(_Part):
    """A file in the project and its SHA-256, so a later edit is noticed."""

    path: str = Field(min_length=1)
    sha256: Fingerprint


class Development(_Part):
    checks: dict[str, bool]
    report: Document


class Holdout(_Part):
    # "not_confirmable" covers both a holdout that wasn't opened and one with
    # too few trades for a clear answer. Neither counts as a failure.
    result: Literal["passed", "failed", "not_confirmable"]
    reason: Literal["too_few_trades", "portfolio"] | None = None
    checks: dict[str, bool] = {}
    report: Document | None = None


class Paper(_Part):
    plan: Document
    plan_approved_at: AwareDatetime
    started_at: AwareDatetime
    ended_at: AwareDatetime
    checks: dict[str, bool]
    report: Document


class PromotionRecord(_Part):
    strategy: str
    variant: str
    kind: str
    rule_set: str
    rules: Fingerprint  # of the research code
    settings: Fingerprint
    development: Development
    holdout: Holdout
    paper: Paper | None = None
    approved_by_user_at: AwareDatetime


@dataclass(frozen=True)
class Setup:
    strategy: str
    variant: str
    kind: str


def problems(
    record: PromotionRecord,
    setup: Setup,
    *,
    rules: str,
    settings: str,
    rule_sets: Mapping[str, RuleSet] = RULE_SETS,
    root: Path = PROJECT_ROOT,
    now: datetime | None = None,
) -> list[str]:
    """Every reason the record doesn't count. An empty list means it passes."""
    now = now or datetime.now(UTC)
    found = []
    if (record.strategy, record.variant, record.kind) != (
        setup.strategy,
        setup.variant,
        setup.kind,
    ):
        found.append("it's for another setup")
    if record.rules != rules:
        found.append("the research code has changed")
    if record.settings != settings:
        found.append("the settings have changed")
    rule_set = rule_sets.get(record.rule_set)
    if rule_set is None:
        return [*found, f"unknown rule set: {record.rule_set}"]
    if rule_set.kind != setup.kind:
        found.append("its rule set is for another kind of signal")

    if not _all_passed(record.development.checks, rule_set.development):
        found.append("development didn't pass every check")
    found += _document_problems(record.development.report, root)

    if record.holdout.result == "passed":
        found += _holdout_problems(record.holdout, rule_set, root)
    elif record.holdout.result == "not_confirmable":
        found += _paper_problems(record, setup, root)
    else:
        found.append("the holdout failed, so paper trading can't be used instead")

    confirmed_at = record.paper.ended_at if record.paper else None
    if confirmed_at and record.approved_by_user_at < confirmed_at:
        found.append("it was approved before paper trading ended")
    if record.approved_by_user_at > now:
        found.append("its approval date is in the future")
    return found


def _holdout_problems(holdout: Holdout, rule_set: RuleSet, root: Path) -> list[str]:
    found = []
    if not rule_set.holdout:
        found.append("these rules don't use the holdout")
    if not _all_passed(holdout.checks, rule_set.holdout):
        found.append("the holdout didn't pass every check")
    if holdout.reason is not None:
        found.append("a passed holdout can't also be unable to confirm the setup")
    if holdout.report is None:
        return [*found, "there's no holdout report"]
    return found + _document_problems(holdout.report, root)


def _paper_problems(record: PromotionRecord, setup: Setup, root: Path) -> list[str]:
    found = []
    reason, paper = record.holdout.reason, record.paper
    if reason is None:
        found.append("there's no reason why the holdout can't confirm it")
    if reason == "portfolio" and setup.kind != "portfolio":
        found.append("only a portfolio can use the portfolio reason")
    # Too few trades is only an unclear result if no other holdout check failed.
    failed = {name for name, passed in record.holdout.checks.items() if not passed}
    if failed - {"trades"}:
        found.append("the holdout failed a check, so paper trading can't be used instead")
    if paper is None:
        return [*found, "there's no paper trading result"]
    if not paper.plan_approved_at < paper.started_at:
        found.append("the paper trading rules weren't approved before it started")
    if not paper.started_at < paper.ended_at:
        found.append("paper trading ended before it started")
    if not _all_passed(paper.checks, PAPER_CHECKS):
        found.append("paper trading didn't pass every check")
    return found + _document_problems(paper.plan, root) + _document_problems(paper.report, root)


def _all_passed(checks: Mapping[str, bool], required: frozenset[str]) -> bool:
    """Every required check is there, and nothing failed, including extra checks."""
    return bool(required) and required <= checks.keys() and all(checks.values())


def _document_problems(document: Document, root: Path) -> list[str]:
    path = (root / document.path).resolve()
    if not path.is_relative_to(root.resolve()):
        return [f"{document.path} is outside the project"]
    if not path.is_file():
        return [f"{document.path} is missing"]
    # Git may change line endings, which doesn't change the document.
    content = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != document.sha256:
        return [f"{document.path} has changed"]
    return []
