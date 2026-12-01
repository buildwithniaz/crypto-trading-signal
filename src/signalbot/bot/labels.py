"""Decides whether a setup's messages need the test label.

They do, unless the config approves the setup AND its promotion record passes.
Any error keeps the label.
"""

import logging
from collections.abc import Mapping
from pathlib import Path

from signalbot.bot.promotion import (
    PROMOTIONS,
    RULE_SETS,
    PromotionRecord,
    RuleSet,
    Setup,
    problems,
)
from signalbot.config import PROJECT_ROOT, AppConfig
from signalbot.research.fingerprint import settings_fingerprint
from signalbot.version import rules_fingerprint

log = logging.getLogger(__name__)

TEST_LABEL = "🧪 TEST — NOT VALIDATED, DO NOT TRADE"


def current_settings(config: AppConfig) -> str:
    """Changing any of these could change a setup's signals or results."""
    return settings_fingerprint(config.regime, config.backtest)


class LabelGate:
    """Checked again for every message, so a changed file brings the label back.

    The code and config can't change while the bot runs, so their fingerprints
    are only calculated once.
    """

    def __init__(
        self,
        config: AppConfig,
        *,
        folder: Path = PROMOTIONS,
        root: Path = PROJECT_ROOT,
        rule_sets: Mapping[str, RuleSet] = RULE_SETS,
    ) -> None:
        self._approved = config.telegram.approved
        self._folder = folder
        self._root = root
        self._rule_sets = rule_sets
        self._rules = rules_fingerprint()
        self._settings = current_settings(config)

    def needs_label(self, setup: Setup) -> bool:
        try:
            return not self._passes(setup)
        except Exception as error:
            log.error("%s stays a test: %s", setup, type(error).__name__)
            return True

    def _passes(self, setup: Setup) -> bool:
        approvals = [
            item
            for item in self._approved
            if (item.strategy, item.variant) == (setup.strategy, setup.variant)
        ]
        if not approvals:
            return False
        if len(approvals) > 1:
            log.warning("%s stays a test: it's approved more than once", setup)
            return False
        text = (self._folder / approvals[0].record).read_text(encoding="utf-8")
        record = PromotionRecord.model_validate_json(text)
        found = problems(
            record,
            setup,
            rules=self._rules,
            settings=self._settings,
            rule_sets=self._rule_sets,
            root=self._root,
        )
        if found:
            log.warning("%s stays a test: %s", setup, "; ".join(found))
        return not found


def has_label(text: str) -> bool:
    """The label must be the whole first line, so it can't be missed."""
    return text.split("\n", 1)[0] == TEST_LABEL
