"""Setups B and C. Each rule is tested on 30m and 1h, for longs and mirrored shorts."""

import numpy as np
import pandas as pd
import pytest
from lookahead import START
from setup_data import mirrored

from signalbot.features.timeframes import STEPS
from signalbot.regime.classifier import Regime
from signalbot.setups.base import CONTEXT, LONG, SHORT, SetupInput, Strategy, find_signals
from signalbot.setups.library import STRATEGIES

Bar = tuple[float, float, float, float]
EVERY = pytest.mark.parametrize(
    ("timeframe", "direction"), [(t, d) for t in ("30m", "1h") for d in (LONG, SHORT)]
)
QUIET: Bar = (99.0, 100.0, 98.0, 99.0)


def make_input(
    bars: list[Bar],
    timeframe: str,
    direction: int,
    *,
    regime: Regime = Regime.RANGE,
    allowed_from: int = 0,
    atr: dict[int, float] | None = None,
    volume: dict[int, float] | None = None,
    levels: dict[int, float] | None = None,
    missing: tuple[int, ...] = (),
) -> SetupInput:
    """A setup table, plus 15m rows that hold the latest close.

    Before bar `allowed_from`, the regime is chaos. ATR is 1 unless it's set.
    """
    step = STEPS[timeframe]
    index = pd.date_range(START + step, periods=len(bars), freq=step)
    if direction == SHORT:
        bars = [(200 - o, 200 - lo, 200 - h, 200 - c) for o, h, lo, c in bars]
    table = pd.DataFrame(bars, columns=["open", "high", "low", "close"], index=index)
    table["atr14"] = 1.0
    table["relative_volume"] = 1.0
    table["swing_low_new"] = np.nan
    table["swing_high_new"] = np.nan
    swing = "swing_low_new" if direction == LONG else "swing_high_new"
    for name, values in (("atr14", atr), ("relative_volume", volume)):
        for bar, value in (values or {}).items():
            table.loc[index[bar], name] = value
    for bar, value in (levels or {}).items():
        table.loc[index[bar], swing] = mirrored(value, direction)
    table.iloc[list(missing)] = np.nan

    times = pd.date_range(START + pd.Timedelta("15min"), index[-1], freq="15min")
    small = table[["close"]].reindex(times, method="ffill")
    for name in CONTEXT:
        small[name] = 0.0
    regimes = pd.DataFrame(
        {"regime": int(regime), "btc_regime": int(Regime.RANGE), "longs_blocked": False},
        index=times,
    )
    regimes.loc[regimes.index < index[allowed_from], "regime"] = int(Regime.CHAOS)
    return SetupInput({"15m": small, timeframe: table}, regimes)


def signals(
    setup: str, rule: str, bars: list[Bar], timeframe: str, direction: int, **options
) -> pd.DataFrame:
    strategy = STRATEGIES[f"{setup}-{timeframe}"]
    variant = next(v for v in strategy.variants if v.rule == rule)
    return find_signals(strategy, variant, make_input(bars, timeframe, direction, **options))


def bars_of(result: pd.DataFrame, timeframe: str) -> list[int]:
    """Which bar gave each signal. This also checks it was known at that bar's close."""
    found = (result.index - START) / STEPS[timeframe] - 1
    assert (found == found.astype(int)).all()
    return [int(bar) for bar in found]


def test_strategies_match_the_approved_plan() -> None:
    assert list(STRATEGIES) == ["A-1h", "B-30m", "B-1h", "C-30m", "C-1h"]
    counts = {name: len(s.variants) for name, s in STRATEGIES.items()}
    assert counts == {"A-1h": 6, "B-30m": 4, "B-1h": 4, "C-30m": 4, "C-1h": 4}
    assert sum(counts.values()) == 22
    for name in ("B-30m", "B-1h", "C-30m", "C-1h"):
        strategy: Strategy = STRATEGIES[name]
        assert strategy.timeframe == name[2:]
        assert strategy.time_stop == 24 * STEPS[name[2:]]
    assert {v.target_r for s in STRATEGIES.values() for v in s.variants} == {1.5, 2.5}
    for name in ("B-30m", "B-1h"):
        assert STRATEGIES[name].long_regimes == {Regime.RANGE}
        assert STRATEGIES[name].short_regimes == {Regime.RANGE}
    for name in ("C-30m", "C-1h"):
        assert STRATEGIES[name].long_regimes == {Regime.RANGE, Regime.TREND_UP}
        assert STRATEGIES[name].short_regimes == {Regime.RANGE, Regime.TREND_DOWN}


# --- B: range breakout -----------------------------------------------------------

BASE = [QUIET] * 24  # a range from 98 to 100
BREAK: Bar = (99.5, 100.6, 99.4, 100.5)
HOLD: Bar = (100.5, 100.8, 100.3, 100.6)  # no retest
RETEST: Bar = (100.5, 100.6, 99.8, 100.4)
LOUD = {24: 1.5}


def breakout(rule: str, bars: list[Bar], timeframe: str, direction: int, **options):  # noqa: ANN201
    settings = {"volume": LOUD} | options
    return signals("B", rule, bars, timeframe, direction, **settings)


@EVERY
def test_immediate_breakout(timeframe: str, direction: int) -> None:
    result = breakout("immediate", [*BASE, BREAK, HOLD], timeframe, direction)
    assert bars_of(result, timeframe) == [24]
    row = result.iloc[0]
    assert row["direction"] == direction
    assert row["price"] == pytest.approx(mirrored(100.5, direction))
    assert row["stop"] == pytest.approx(mirrored(99.15, direction))


@EVERY
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"close": 100.11}, True),
        ({"close": 100.09}, False),
        ({"volume": 1.49}, False),
        ({"bottom": 95.01}, True),
        ({"bottom": 94.99}, False),
    ],
)
def test_breakout_limits(
    timeframe: str, direction: int, changes: dict[str, float], expected: bool
) -> None:
    base = list(BASE)
    base[0] = (99.0, 100.0, changes.get("bottom", 98.0), 99.0)
    bar: Bar = (99.5, 100.6, 99.4, changes.get("close", 100.5))
    volume = {24: changes.get("volume", 1.5)}
    result = breakout("immediate", [*base, bar], timeframe, direction, volume=volume)
    assert bars_of(result, timeframe) == ([24] if expected else [])


@EVERY
def test_range_is_exactly_the_previous_24_bars(timeframe: str, direction: int) -> None:
    older: Bar = (99.0, 105.0, 90.0, 99.0)
    result = breakout(
        "immediate", [older, *BASE, BREAK], timeframe, direction, volume={25: 1.5}
    )
    assert bars_of(result, timeframe) == [25]
    inside = [older, *BASE[1:], BREAK]
    assert breakout("immediate", inside, timeframe, direction).empty
    assert breakout("immediate", [*BASE[1:], BREAK], timeframe, direction, volume={23: 2}).empty


@EVERY
def test_breakout_bar_cannot_loosen_its_own_limits(timeframe: str, direction: int) -> None:
    wide = [(99.0, 100.0, 94.5, 99.0), *BASE[1:]]  # 5.5 wide
    bars = [*wide, (99.5, 100.6, 99.4, 100.5)]
    assert breakout("immediate", bars, timeframe, direction, atr={24: 1.2}).empty
    assert len(breakout("immediate", bars, timeframe, direction, atr={23: 1.2})) == 1


@EVERY
def test_retest(timeframe: str, direction: int) -> None:
    bars = [*BASE, BREAK, HOLD, RETEST, RETEST]
    result = breakout("retest", bars, timeframe, direction)
    assert bars_of(result, timeframe) == [26]
    assert result["stop"].iloc[0] == pytest.approx(mirrored(99.55, direction))


@EVERY
@pytest.mark.parametrize(
    ("bar", "expected"),
    [
        ((100.5, 100.6, 100.09, 100.4), True),
        ((100.5, 100.6, 100.11, 100.4), False),  # not close enough to the range high
        ((100.5, 100.6, 99.8, 100.0), False),  # closes at the range high, not above it
    ],
)
def test_retest_limits(timeframe: str, direction: int, bar: Bar, expected: bool) -> None:
    result = breakout("retest", [*BASE, BREAK, bar], timeframe, direction)
    assert bars_of(result, timeframe) == ([25] if expected else [])


@EVERY
@pytest.mark.parametrize(("waits", "expected"), [(5, True), (6, False)])
def test_retest_must_come_within_six_bars(
    timeframe: str, direction: int, waits: int, expected: bool
) -> None:
    bars = [*BASE, BREAK, *[HOLD] * waits, RETEST]
    result = breakout("retest", bars, timeframe, direction)
    assert bars_of(result, timeframe) == ([25 + waits] if expected else [])


@EVERY
@pytest.mark.parametrize(("close", "expected"), [(99.51, True), (99.49, False)])
def test_close_back_inside_the_range_cancels(
    timeframe: str, direction: int, close: float, expected: bool
) -> None:
    back: Bar = (100.0, 100.2, 99.3, close)
    result = breakout("retest", [*BASE, BREAK, back, RETEST], timeframe, direction)
    assert bars_of(result, timeframe) == ([26] if expected else [])


@EVERY
def test_retest_limits_use_the_atr_from_before_the_breakout(
    timeframe: str, direction: int
) -> None:
    near: Bar = (100.5, 100.6, 100.15, 100.4)
    bars = [*BASE, BREAK, near]
    assert breakout("retest", bars, timeframe, direction, atr={24: 2.0, 25: 1.0}).empty


@EVERY
def test_blocked_retest_can_still_give_a_later_signal(timeframe: str, direction: int) -> None:
    bars = [*BASE, BREAK, RETEST, RETEST, RETEST]
    result = breakout("retest", bars, timeframe, direction, allowed_from=26)
    assert bars_of(result, timeframe) == [26]


@EVERY
@pytest.mark.parametrize("missing", [5, 23, 25])
def test_missing_bar_stops_breakouts(timeframe: str, direction: int, missing: int) -> None:
    bars = [*BASE, BREAK, HOLD, RETEST]
    assert breakout("retest", bars, timeframe, direction, missing=(missing,)).empty


@EVERY
@pytest.mark.parametrize("regime", [r for r in Regime if r != Regime.RANGE])
def test_breakouts_only_in_a_range(timeframe: str, direction: int, regime: Regime) -> None:
    for rule, bars in (
        ("immediate", [*BASE, BREAK]),
        ("retest", [*BASE, BREAK, RETEST]),
    ):
        assert breakout(rule, bars, timeframe, direction, regime=regime).empty


# --- C: failed breakout ------------------------------------------------------------

LEVEL = 98.0
CALM: Bar = (99.0, 99.5, 98.5, 99.0)
SWEEP: Bar = (98.6, 98.8, 97.5, 98.4)  # 0.5 ATR below the level, then back above it
BELOW: Bar = (98.6, 98.8, 97.5, 97.8)  # 0.5 ATR below, and closes there
RECOVER: Bar = (97.8, 98.6, 97.7, 98.4)
AFTER = [CALM] * 13  # the swing is confirmed at bar 0, so bar 13 is 13 bars later


def sweep(rule: str, bars: list[Bar], timeframe: str, direction: int, **options):  # noqa: ANN201
    settings = {"levels": {0: LEVEL}} | options
    return signals("C", rule, bars, timeframe, direction, **settings)


@EVERY
@pytest.mark.parametrize("rule", ["same-bar", "within-3"])
def test_sweep_and_recovery_on_the_same_bar(timeframe: str, direction: int, rule: str) -> None:
    result = sweep(rule, [*AFTER, SWEEP, CALM], timeframe, direction)
    assert bars_of(result, timeframe) == [13]
    row = result.iloc[0]
    assert row["direction"] == direction
    assert row["stop"] == pytest.approx(mirrored(97.25, direction))


@EVERY
@pytest.mark.parametrize(
    ("rule", "below", "expected"),
    [
        ("same-bar", 1, False),
        ("within-3", 1, True),
        ("within-3", 2, True),
        ("within-3", 3, False),
    ],
)
def test_recovery_time(
    timeframe: str, direction: int, rule: str, below: int, expected: bool
) -> None:
    bars = [*AFTER, *[BELOW] * below, RECOVER]
    result = sweep(rule, bars, timeframe, direction)
    assert bars_of(result, timeframe) == ([13 + below] if expected else [])


@EVERY
@pytest.mark.parametrize(
    ("low", "expected"), [(97.91, False), (97.89, True), (97.01, True), (96.99, False)]
)
def test_depth_limits(timeframe: str, direction: int, low: float, expected: bool) -> None:
    bar: Bar = (98.6, 98.8, low, 98.4)
    result = sweep("same-bar", [*AFTER, bar], timeframe, direction)
    assert bars_of(result, timeframe) == ([13] if expected else [])


@EVERY
def test_going_deeper_later_cancels_it(timeframe: str, direction: int) -> None:
    deeper: Bar = (97.8, 97.9, 96.9, 97.5)
    assert sweep("within-3", [*AFTER, BELOW, deeper, RECOVER], timeframe, direction).empty


@EVERY
def test_close_must_be_above_the_level(timeframe: str, direction: int) -> None:
    equal: Bar = (98.6, 98.8, 97.5, LEVEL)
    assert sweep("same-bar", [*AFTER, equal], timeframe, direction).empty


@EVERY
def test_stop_uses_the_lowest_point_of_the_whole_move(timeframe: str, direction: int) -> None:
    lower: Bar = (97.8, 97.9, 97.2, 97.5)
    result = sweep("within-3", [*AFTER, BELOW, lower, RECOVER], timeframe, direction)
    assert result["stop"].iloc[0] == pytest.approx(mirrored(96.95, direction))


@EVERY
def test_level_age_limits(timeframe: str, direction: int) -> None:
    oldest = int(pd.Timedelta(days=5) / STEPS[timeframe])
    for age, expected in ((11, False), (12, True), (oldest, True), (oldest + 1, False)):
        result = sweep("same-bar", [CALM] * age + [SWEEP], timeframe, direction)
        assert bars_of(result, timeframe) == ([age] if expected else []), age


@EVERY
@pytest.mark.parametrize(("low", "expected"), [(98.0, True), (97.99, False)])
def test_even_a_small_earlier_break_ends_the_level(
    timeframe: str, direction: int, low: float, expected: bool
) -> None:
    bars = [*AFTER, SWEEP]
    bars[6] = (99.0, 99.5, low, 99.0)
    result = sweep("same-bar", bars, timeframe, direction)
    assert bars_of(result, timeframe) == ([13] if expected else [])


@EVERY
def test_level_gives_only_one_signal(timeframe: str, direction: int) -> None:
    result = sweep("within-3", [*AFTER, SWEEP, SWEEP, SWEEP], timeframe, direction)
    assert bars_of(result, timeframe) == [13]


@EVERY
def test_latest_level_that_is_old_enough_is_used(timeframe: str, direction: int) -> None:
    bars = [CALM] * 20 + [(98.6, 98.8, 97.8, 98.4)]
    # The level at bar 3 is the latest one. The level at bar 15 is too new.
    result = sweep("same-bar", bars, timeframe, direction, levels={0: 96.0, 3: 98.0, 15: 98.2})
    assert bars_of(result, timeframe) == [20]
    # If the latest level isn't reached, an older one isn't used instead.
    result = sweep("same-bar", bars, timeframe, direction, levels={0: 98.0, 3: 97.0})
    assert result.empty


@EVERY
def test_sweep_bar_cannot_loosen_its_own_depth_limit(timeframe: str, direction: int) -> None:
    deep: Bar = (98.6, 98.8, 96.8, 98.4)  # 1.2 below the level
    bars = [*AFTER, deep]
    assert sweep("same-bar", bars, timeframe, direction, atr={13: 1.5}).empty
    assert len(sweep("same-bar", bars, timeframe, direction, atr={12: 1.5})) == 1


@EVERY
def test_blocked_sweep_can_still_give_a_later_signal(timeframe: str, direction: int) -> None:
    bars = [*AFTER, SWEEP, RECOVER]
    late = {"allowed_from": 14}
    assert bars_of(sweep("within-3", bars, timeframe, direction, **late), timeframe) == [14]
    assert sweep("same-bar", bars, timeframe, direction, **late).empty


@EVERY
@pytest.mark.parametrize("missing", [5, 12])
def test_missing_bar_clears_every_level(timeframe: str, direction: int, missing: int) -> None:
    bars = [*AFTER, SWEEP]
    assert sweep("within-3", bars, timeframe, direction, missing=(missing,)).empty


@EVERY
def test_missing_bar_ends_a_sweep(timeframe: str, direction: int) -> None:
    bars = [*AFTER, BELOW, CALM, RECOVER]
    assert sweep("within-3", bars, timeframe, direction, missing=(14,)).empty


@EVERY
def test_sweeps_are_allowed_in_a_range_or_with_the_trend(timeframe: str, direction: int) -> None:
    trend = Regime.TREND_UP if direction == LONG else Regime.TREND_DOWN
    for regime in Regime:
        result = sweep("same-bar", [*AFTER, SWEEP], timeframe, direction, regime=regime)
        assert (len(result) == 1) == (regime in (Regime.RANGE, trend)), regime


@pytest.mark.parametrize("name", ["A-1h", "B-1h", "C-1h"])
def test_unknown_rules_are_refused(name: str) -> None:
    strategy = STRATEGIES[name]
    variant = strategy.variants[0].__class__("x", "unknown", 2.0)
    data = make_input([*AFTER, SWEEP], "1h", LONG)
    with pytest.raises(ValueError, match="unknown"):
        find_signals(strategy, variant, data)
