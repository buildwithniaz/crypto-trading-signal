"""The descriptive clustering measures, on hand-made trades."""

import importlib.util
import sys

import pandas as pd
import pytest

from signalbot.config import PROJECT_ROOT

spec = importlib.util.spec_from_file_location(
    "describe_clustering", PROJECT_ROOT / "scripts" / "describe_round2_clustering.py"
)
describe_module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
sys.modules["describe_clustering"] = describe_module
spec.loader.exec_module(describe_module)  # type: ignore[union-attr]
Signal, describe, group_sizes = describe_module.Signal, describe_module.describe, describe_module.group_sizes

T = pd.Timestamp("2025-01-01", tz="UTC")
H = pd.Timedelta(hours=1)


def test_near_counts_only_other_coins_and_the_right_window() -> None:
    signals = [
        Signal(T, "A", 1, "1"),
        Signal(T + 20 * H, "B", 1, "1"),  # within 1 day of A
        Signal(T + 50 * H, "A", -1, "1"),  # within 3 days of B, but not 1
        Signal(T + 30 * 24 * H, "C", 1, "2"),  # alone
    ]
    found = describe(signals)
    assert found["trades"] == 4
    assert found["near 1d"] == pytest.approx(2 / 4)
    assert found["near 3d"] == pytest.approx(3 / 4)
    # The third is a short, and its only neighbour is a long.
    assert found["same direction 3d"] == pytest.approx(2 / 4)
    assert describe([]) == {}


def test_groups_match_the_matchings_24_hour_rule() -> None:
    signals = [
        Signal(T, "A", 1, "1"),
        Signal(T + 20 * H, "B", 1, "1"),
        Signal(T + 40 * H, "C", 1, "1"),  # 40 hours after the first, so a new group
        Signal(T + 41 * H, "D", 1, "2"),  # another fold, so a new group
    ]
    assert group_sizes(signals) == [2, 1, 1]
    found = describe(signals)
    assert found["average group"] == pytest.approx(4 / 3)
    assert found["in groups of 2+"] == pytest.approx(2 / 4)
