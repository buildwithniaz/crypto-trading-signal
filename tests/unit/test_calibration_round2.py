"""The grouped calibration's cases, seeds and stop rule, fixed before it runs."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from signalbot.config import PROJECT_ROOT
from signalbot.setups.base import LONG, SHORT

SCRIPT = PROJECT_ROOT / "scripts" / "calibrate_round2.py"


def load(path: Path, name: str):  # noqa: ANN201
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


calibration = load(SCRIPT, "calibrate_round2_under_test")


def test_the_eight_cases_run_in_the_approved_order() -> None:
    assert calibration.CASES == (
        "H1 separate", "H1 clustered", "H1 nearby", "H1 waves",
        "H3 separate", "H3 clustered", "H3 nearby", "H3 waves",
    )  # fmt: skip
    assert calibration.RANDOM_RUNS == 999
    assert calibration.INTENDED == {"random": 0.01, "bootstrap": 0.05, "both": 0.01}


def test_stop_limits() -> None:
    limit = calibration.stop_limit
    assert (limit(400, 0.01), limit(400, 0.05), limit(800, 0.01), limit(800, 0.05)) == (
        9, 28, 14, 51,
    )  # fmt: skip


def results(random: int, bootstrap: int, both: int, untested: int = 0) -> list:
    """400 markets with these passes. `both` are counted in the other two."""
    found = []
    for number in range(400 - untested):
        found.append(
            {
                "random": number < random,
                "bootstrap": number < both or random <= number < random + bootstrap - both,
                "trades": 100, "groups": 50, "largest": 3, "grouped": 60, "wider": 0,
            }  # fmt: skip
        )
    return found + [None] * untested


def test_every_case_checks_every_test_at_its_limit_and_one_below() -> None:
    summary = calibration.summarise
    fine = summary("H1 clustered", 400, results(8, 27, 8))
    assert not any(fine[test]["too high"] for test in ("random", "bootstrap", "both"))
    assert [fine[t]["passes"] for t in ("random", "bootstrap", "both")] == [8, 27, 8]
    # The random test alone is checked in clustered cases too.
    assert summary("H1 clustered", 400, results(9, 27, 1))["random"]["too high"]
    assert summary("H1 waves", 400, results(5, 28, 1))["bootstrap"]["too high"]
    assert summary("H3 nearby", 400, results(9, 9, 9))["both"]["too high"]
    assert not summary("H3 nearby", 400, results(8, 8, 8))["both"]["too high"]


def test_more_than_1_percent_untested_stops_the_run() -> None:
    summary = calibration.summarise
    assert not summary("H3 waves", 400, results(0, 0, 0, untested=4))["untested too high"]
    found = summary("H3 waves", 400, results(0, 0, 0, untested=5))
    assert found["untested too high"] and found["not tested"] == 5


def reports(changes: dict[str, list] | None = None) -> dict:
    found = {case: calibration.summarise(case, 400, results(4, 20, 4)) for case in calibration.CASES}
    for case, values in (changes or {}).items():
        found[case] = calibration.summarise(case, 400, values)
    return found


def test_h1_and_h3_combined_are_checked_for_each_type() -> None:
    fine = reports()
    pairs = calibration.combined(fine)
    assert [pair["combined"] for pair in pairs] == [
        f"H1 + H3 {kind}" for kind in ("separate", "clustered", "nearby", "waves")
    ]
    assert all(pair["markets"] == 800 for pair in pairs)
    assert calibration.verdict(fine, pairs) == "No limit was reached."
    # 8 and 6 are each fine alone, but 14 of 800 is too many.
    high = reports({"H1 nearby": results(8, 20, 8), "H3 nearby": results(6, 20, 6)})
    pairs = calibration.combined(high)
    assert pairs[2]["both"]["too high"] and pairs[2]["random"]["too high"]
    assert not any(high[c]["both"]["too high"] for c in ("H1 nearby", "H3 nearby"))
    assert calibration.verdict(high, pairs).startswith("STOP")
    lower = reports({"H1 nearby": results(7, 20, 7), "H3 nearby": results(6, 20, 6)})
    assert calibration.verdict(lower, calibration.combined(lower)) == "No limit was reached."


def test_a_missing_case_is_never_a_pass_and_a_stop_is_always_reported() -> None:
    partial = reports()
    del partial["H3 waves"]
    assert calibration.verdict(partial, calibration.combined(partial)).startswith("INCOMPLETE")
    partial["H1 separate"] = calibration.summarise("H1 separate", 400, results(9, 9, 9))
    assert calibration.verdict(partial, calibration.combined(partial)).startswith("STOP")


# --- seeds and signals ----------------------------------------------------------------------------


def test_old_cases_keep_their_seeds_and_new_cases_get_their_own() -> None:
    def same(a: np.random.Generator, b: np.random.Generator) -> bool:
        return bool((a.random(5) == b.random(5)).all())

    seed = calibration.market_random
    rng = np.random.default_rng
    assert same(seed("H3", "clustered", 7), rng([7, 1, True, True]))
    assert same(seed("H1", "separate", 7), rng([7, 1, False, False]))
    assert same(seed("H1", "nearby", 7), rng([7, 3, 0, 0]))
    assert same(seed("H3", "waves", 7), rng([7, 3, 1, 1]))


CLOSES = np.arange(1000, 1000 + 16 * 400, 16)
COINS = tuple(f"C{n}" for n in range(6))


def test_nearby_signals_follow_the_approved_rules() -> None:
    found = calibration.trade_signals(np.random.default_rng(1), "nearby", "H3", CLOSES, COINS)
    # The same draws, in the approved order, written separately.
    random = np.random.default_rng(1)
    expected: dict[str, dict[int, int]] = {coin: {} for coin in COINS}
    starts = random.choice(CLOSES[:-5], 60, replace=False)
    for row in starts:
        direction = int(random.choice([LONG, SHORT]))
        coins = random.choice(COINS, int(random.integers(2, 4)), replace=False)
        delays = random.integers(0, 6, size=len(coins))
        assert 2 <= len(coins) <= 3 and set(delays) <= set(range(6))
        for coin, delay in zip(coins, delays, strict=True):
            expected[str(coin)][int(row) + 16 * int(delay)] = direction
    assert found == expected
    assert all(row in set(CLOSES) for rows in found.values() for row in rows)


def test_wave_signals_follow_the_approved_rules() -> None:
    found = calibration.trade_signals(np.random.default_rng(2), "waves", "H1", CLOSES, COINS)
    random = np.random.default_rng(2)
    expected: dict[str, dict[int, int]] = {coin: {} for coin in COINS}
    starts = random.choice(CLOSES[:-36], 30, replace=False)  # 30 waves, 90 clusters
    for row in starts:
        direction = int(random.choice([LONG, SHORT]))
        gaps = random.integers(6, 19, size=2)  # 24-72 hours
        assert all(6 <= gap <= 18 for gap in gaps)
        for steps in (0, int(gaps[0]), int(gaps.sum())):
            for coin in random.choice(COINS, int(random.integers(2, 4)), replace=False):
                expected[str(coin)][int(row) + 16 * steps] = direction
    assert found == expected


@pytest.mark.parametrize("case", ["H1 separate", "H1 clustered", "H3 separate", "H3 clustered"])
def test_old_cases_have_exactly_the_first_calibrations_trades(case: str) -> None:
    name, kind = case.split()
    trades = calibration.make_trades(name, kind, 3)["trades"]
    assert len(trades) > 50
    assert repr(calibration.old_trades(name, kind, 3)) == repr(trades)


def test_the_old_script_is_the_one_used_for_the_first_calibration() -> None:
    import hashlib

    content = calibration.OLD_SCRIPT.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(content).hexdigest() == (
        "adc76967b7eed56f0b86fdc5e08247e5ff2e64ce200c0ee066fe2f359b823b06"
    )
    old = PROJECT_ROOT / "tests" / "unit" / "matched_before_grouping.py"
    assert hashlib.sha256(old.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == (
        "c0f55183a9318aad895666e696ffbce2464a163aabe262ea1e5c65900ca9206f"
    )


def test_a_changed_trade_stops_the_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(calibration, "old_trades", lambda *_: ())
    with pytest.raises(RuntimeError, match="the trades changed"):
        calibration.trade_case("H1", "clustered", 3)
