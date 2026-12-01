"""A setup only loses its test label with config approval AND a passing record."""

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from signalbot.bot.labels import TEST_LABEL, LabelGate, current_settings, has_label
from signalbot.bot.promotion import PROMOTIONS, RULE_SETS, RuleSet, Setup
from signalbot.config import AppConfig, load_config
from signalbot.setups.library import STRATEGIES
from signalbot.version import rules_fingerprint

SETUP = Setup("B-1h", "immediate-1.5R", "single")
PORTFOLIO = Setup("made-up-portfolio", "weekly", "portfolio")
# A made-up rule set for a future kind of signal. The holdout can't be used.
WITH_PORTFOLIO = {
    **RULE_SETS,
    "made-up": RuleSet("portfolio", frozenset({"sharpe", "final_variant"}), frozenset()),
}
Change = Callable[[dict[str, Any]], None]


def config_approving(*setups: Setup) -> AppConfig:
    raw = load_config().model_dump()
    raw["telegram"]["approved"] = [
        {"strategy": s.strategy, "variant": s.variant, "record": "record.json"} for s in setups
    ]
    return AppConfig.model_validate(raw)


@pytest.fixture
def make_gate(tmp_path: Path) -> Callable[..., LabelGate]:
    """A gate that reads its record from a temporary folder, never the real one."""

    def make(record: dict[str, Any] | str | None, *approved: Setup) -> LabelGate:
        if record is not None:
            text = record if isinstance(record, str) else json.dumps(record)
            (tmp_path / "record.json").write_text(text, encoding="utf-8")
        config = config_approving(*approved)
        return LabelGate(config, folder=tmp_path, root=tmp_path, rule_sets=WITH_PORTFOLIO)

    return make


@pytest.fixture
def document(tmp_path: Path) -> Callable[[str], dict[str, str]]:
    def make(name: str) -> dict[str, str]:
        content = f"made-up {name}\n".encode()
        (tmp_path / name).write_bytes(content)
        return {"path": name, "sha256": hashlib.sha256(content).hexdigest()}

    return make


@pytest.fixture
def holdout_record(document: Callable[[str], dict[str, str]]) -> dict[str, Any]:
    """Passed development and the holdout."""
    rules = RULE_SETS["round-1"]
    return {
        "strategy": SETUP.strategy,
        "variant": SETUP.variant,
        "kind": SETUP.kind,
        "rule_set": "round-1",
        "rules": rules_fingerprint(),
        "settings": current_settings(load_config()),
        "development": {
            "checks": dict.fromkeys(rules.development, True),
            "report": document("development.md"),
        },
        "holdout": {
            "result": "passed",
            "checks": dict.fromkeys(rules.holdout, True),
            "report": document("holdout.md"),
        },
        "approved_by_user_at": "2026-11-30T00:00:00Z",
    }


@pytest.fixture
def paper_record(
    holdout_record: dict[str, Any], document: Callable[[str], dict[str, str]]
) -> dict[str, Any]:
    """Passed development and paper trading. The holdout had too few trades."""
    return holdout_record | {
        "holdout": {"result": "not_confirmable", "reason": "too_few_trades"},
        "paper": {
            "plan": document("plan.md"),
            "plan_approved_at": "2026-09-01T00:00:00Z",
            "started_at": "2026-09-02T00:00:00Z",
            "ended_at": "2026-11-01T00:00:00Z",
            "checks": {"sample": True, "result": True, "drawdown": True},
            "report": document("paper.md"),
        },
    }


# --- the real config ------------------------------------------------------


def test_every_real_setup_is_labelled() -> None:
    gate = LabelGate(load_config())
    for strategy in STRATEGIES.values():
        for variant in strategy.variants:
            assert gate.needs_label(Setup(strategy.name, variant.name, "single"))


def test_no_real_records_exist() -> None:
    assert load_config().telegram.approved == []
    assert list(PROMOTIONS.glob("*.json")) == []


def test_unknown_and_future_setups_are_labelled() -> None:
    gate = LabelGate(load_config())
    for name, kind in (("H1", "single"), ("H2a", "portfolio"), ("", "")):
        assert gate.needs_label(Setup(name, "any", kind))


def test_the_label_is_exactly_what_the_user_chose() -> None:
    assert TEST_LABEL == "🧪 TEST — NOT VALIDATED, DO NOT TRADE"
    assert has_label(f"{TEST_LABEL}\nrest")
    for text in ("", "rest", f"rest\n{TEST_LABEL}", f"{TEST_LABEL}!", f" {TEST_LABEL}"):
        assert not has_label(text)


# --- both are needed --------------------------------------------------------


def test_approval_and_a_passing_holdout_drop_the_label(make_gate, holdout_record) -> None:
    gate = make_gate(holdout_record, SETUP)
    assert not gate.needs_label(SETUP)
    # Only for that exact strategy, variant and kind.
    assert gate.needs_label(Setup("B-30m", SETUP.variant, "single"))
    assert gate.needs_label(Setup(SETUP.strategy, "immediate-2.5R", "single"))
    assert gate.needs_label(Setup(SETUP.strategy, SETUP.variant, "portfolio"))


def test_approval_and_passing_paper_trading_drop_the_label(make_gate, paper_record) -> None:
    assert not make_gate(paper_record, SETUP).needs_label(SETUP)


def test_approval_without_a_record_keeps_the_label(make_gate) -> None:
    assert make_gate(None, SETUP).needs_label(SETUP)


def test_a_record_without_approval_keeps_the_label(
    make_gate, holdout_record, paper_record
) -> None:
    for record in (holdout_record, paper_record):
        assert make_gate(record).needs_label(SETUP)
        assert make_gate(record, Setup("B-30m", SETUP.variant, "single")).needs_label(SETUP)


def test_approving_a_setup_twice_keeps_the_label(make_gate, holdout_record) -> None:
    assert make_gate(holdout_record, SETUP, SETUP).needs_label(SETUP)


# --- the record must pass ---------------------------------------------------


def test_development_alone_is_never_enough(make_gate, holdout_record) -> None:
    for holdout in (
        {"result": "not_confirmable", "reason": "too_few_trades"},
        {"result": "not_confirmable"},
        {"result": "passed"},
    ):
        record = holdout_record | {"holdout": holdout}
        assert make_gate(record, SETUP).needs_label(SETUP)
    record = {k: v for k, v in holdout_record.items() if k != "holdout"}
    assert make_gate(record, SETUP).needs_label(SETUP)


@pytest.mark.parametrize("name", sorted(RULE_SETS["round-1"].development))
def test_every_development_check_is_required(
    make_gate, holdout_record, paper_record, name: str
) -> None:
    for original in (holdout_record, paper_record):
        failed, missing = copy.deepcopy(original), copy.deepcopy(original)
        failed["development"]["checks"][name] = False
        del missing["development"]["checks"][name]
        assert make_gate(failed, SETUP).needs_label(SETUP)
        assert make_gate(missing, SETUP).needs_label(SETUP)


@pytest.mark.parametrize("name", sorted(RULE_SETS["round-1"].holdout))
def test_every_holdout_check_is_required(make_gate, holdout_record, name: str) -> None:
    failed, missing = copy.deepcopy(holdout_record), copy.deepcopy(holdout_record)
    failed["holdout"]["checks"][name] = False
    del missing["holdout"]["checks"][name]
    assert make_gate(failed, SETUP).needs_label(SETUP)
    assert make_gate(missing, SETUP).needs_label(SETUP)


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.update(strategy="B-30m"),
        lambda r: r.update(variant="immediate-2.5R"),
        lambda r: r.update(kind="portfolio"),
        lambda r: r.update(rules="0" * 64),
        lambda r: r.update(settings="0" * 64),
        lambda r: r.update(rule_set="made-up"),
        lambda r: r.update(rule_set="unknown"),
        lambda r: r.update(approved_by_user_at="2999-01-01T00:00:00Z"),
        lambda r: r.update(approved_by_user_at="2026-11-30T00:00:00"),
        lambda r: r.pop("approved_by_user_at"),
        lambda r: r.update(extra="value"),
        lambda r: r["development"]["checks"].update(extra=False),
        lambda r: r["development"]["checks"].update(trades="true"),
        lambda r: r["development"]["checks"].update(trades=1),
        lambda r: r["development"]["report"].update(sha256="0" * 64),
        lambda r: r["development"]["report"].update(path="missing.md"),
        lambda r: r["development"]["report"].update(path="../outside.md"),
        lambda r: r["holdout"].update(result="failed"),
        lambda r: r["holdout"].update(reason="too_few_trades"),
        lambda r: r["holdout"]["report"].update(sha256="0" * 64),
        lambda r: r["holdout"].pop("report"),
    ],
)
def test_a_changed_or_incomplete_holdout_record_keeps_the_label(
    make_gate, holdout_record, change: Change
) -> None:
    change(holdout_record)
    assert make_gate(holdout_record, SETUP).needs_label(SETUP)


@pytest.mark.parametrize("text", ["", "{", "null", "[]", "{}"])
def test_an_unreadable_record_keeps_the_label(make_gate, text: str) -> None:
    assert make_gate(text, SETUP).needs_label(SETUP)


def test_changing_a_report_later_brings_the_label_back(
    make_gate, holdout_record, tmp_path: Path
) -> None:
    gate = make_gate(holdout_record, SETUP)
    assert not gate.needs_label(SETUP)
    (tmp_path / "holdout.md").write_text("changed")
    assert gate.needs_label(SETUP)


# --- paper trading conditions (round 2, decision 6) -------------------------


def test_a_failed_holdout_rules_out_paper_trading(make_gate, paper_record) -> None:
    paper_record["holdout"] = {"result": "failed"}
    assert make_gate(paper_record, SETUP).needs_label(SETUP)
    # Too few trades doesn't hide another failed check.
    paper_record["holdout"] = {
        "result": "not_confirmable",
        "reason": "too_few_trades",
        "checks": {"trades": False, "expectancy": False},
    }
    assert make_gate(paper_record, SETUP).needs_label(SETUP)


def test_too_few_holdout_trades_is_not_a_failure(make_gate, paper_record) -> None:
    paper_record["holdout"]["checks"] = {"trades": False, "expectancy": True}
    assert not make_gate(paper_record, SETUP).needs_label(SETUP)


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["holdout"].update(reason=None),
        lambda r: r["holdout"].update(reason="portfolio"),
        lambda r: r["holdout"].update(reason="other"),
        lambda r: r.pop("paper"),
        # The rules must be approved before it starts, not at the same time or later.
        lambda r: r["paper"].update(plan_approved_at="2026-09-02T00:00:00Z"),
        lambda r: r["paper"].update(plan_approved_at="2026-10-01T00:00:00Z"),
        lambda r: r["paper"].pop("plan_approved_at"),
        lambda r: r["paper"].update(ended_at="2026-09-01T12:00:00Z"),
        lambda r: r.update(approved_by_user_at="2026-10-31T00:00:00Z"),
        lambda r: r["paper"]["plan"].update(sha256="0" * 64),
        lambda r: r["paper"]["report"].update(sha256="0" * 64),
        *(
            lambda r, name=name: r["paper"]["checks"].update({name: False})
            for name in ("sample", "result", "drawdown")
        ),
        *(
            lambda r, name=name: r["paper"]["checks"].pop(name)
            for name in ("sample", "result", "drawdown")
        ),
    ],
)
def test_every_paper_trading_condition_is_required(
    make_gate, paper_record, change: Change
) -> None:
    change(paper_record)
    assert make_gate(paper_record, SETUP).needs_label(SETUP)


def test_a_future_portfolio_can_use_paper_trading(make_gate, paper_record) -> None:
    paper_record.update(
        strategy=PORTFOLIO.strategy,
        variant=PORTFOLIO.variant,
        kind=PORTFOLIO.kind,
        rule_set="made-up",
        holdout={"result": "not_confirmable", "reason": "portfolio"},
    )
    paper_record["development"]["checks"] = {"sharpe": True, "final_variant": True}
    assert not make_gate(paper_record, PORTFOLIO).needs_label(PORTFOLIO)
    # Its rules don't use the holdout, so it can't pass that way.
    paper_record["holdout"] = {"result": "passed"}
    assert make_gate(paper_record, PORTFOLIO).needs_label(PORTFOLIO)
