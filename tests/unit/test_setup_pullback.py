"""Setup A's rules. Each test runs for longs and for mirrored shorts."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from lookahead import START
from setup_data import Bar, hour, mirrored, setup_input

from signalbot.regime.classifier import Regime
from signalbot.setups.base import LONG, SHORT, find_signals, stop_is_valid
from signalbot.setups.library import STRATEGIES

A = STRATEGIES["A-1h"]
EMA20 = A.variants[0]
BOTH = pytest.mark.parametrize("direction", [LONG, SHORT])

AWAY = hour(101, 101.5, 100.8, 101.2)  # closes over 1 ATR above the anchor at 100
NEAR = hour(100.8, 100.9, 100.5, 100.6)  # no touch
TOUCH = hour(100.6, 100.6, 99.9, 100.2)
FLAT: Bar = (100.2, 100.3, 100.1, 100.2)
TRIGGER: Bar = (100.2, 101.0, 100.1, 100.9)  # above every high in TOUCH


def signals(path: list[Bar], direction: int = LONG, **options) -> pd.DataFrame:
    settings = {"ema20": 100.0, "atr14": 1.0} | options
    return find_signals(A, EMA20, setup_input(path, direction, **settings))


def row_time(row: int) -> pd.Timestamp:
    return START + (row + 1) * pd.Timedelta("15min")


def test_variants_match_the_approved_plan() -> None:
    assert [v.name for v in A.variants] == [
        "ema20-1.5R", "ema20-2.5R", "ema50-1.5R", "ema50-2.5R", "vwap-1.5R", "vwap-2.5R",
    ]  # fmt: skip
    assert A.time_stop == pd.Timedelta(hours=24)
    assert A.long_regimes == {Regime.TREND_UP}
    assert A.short_regimes == {Regime.TREND_DOWN}


@BOTH
def test_pullback_and_trigger_give_one_signal(direction: int) -> None:
    path = AWAY + NEAR + TOUCH + [TRIGGER] + [TRIGGER] * 3
    result = signals(path, direction)
    assert list(result.index) == [row_time(12)]
    row = result.iloc[0]
    assert row["direction"] == direction
    assert row["price"] == pytest.approx(mirrored(100.9, direction))
    # 0.25 ATR beyond the lowest low since the touch.
    assert row["stop"] == pytest.approx(mirrored(99.65, direction))
    assert row["atr"] == 1.0


@BOTH
@pytest.mark.parametrize(("offset", "expected"), [(1, True), (4, True), (5, False)])
def test_trigger_must_be_one_of_the_next_four_bars(
    direction: int, offset: int, expected: bool
) -> None:
    # The wait is lower than the touch's high but isn't a touch itself.
    wait: Bar = (100.4, 100.45, 100.35, 100.4)
    jump: Bar = (100.4, 101.0, 100.35, 100.9)
    path = AWAY + NEAR + TOUCH + [wait] * (offset - 1) + [jump] + [wait] * (8 - offset)
    result = signals(path, direction)
    assert list(result.index) == ([row_time(11 + offset)] if expected else [])


@BOTH
def test_bar_that_closes_the_touch_hour_is_not_a_trigger(direction: int) -> None:
    # It would be a valid trigger if it were later.
    touch = TOUCH[:3] + [(100.2, 101.0, 100.1, 100.8)]
    assert signals(AWAY + NEAR + touch + [FLAT] * 4, direction).empty


@BOTH
def test_price_must_first_move_away_from_the_anchor(direction: int) -> None:
    assert signals(NEAR + NEAR + TOUCH + [TRIGGER] * 4, direction).empty
    almost = hour(100.8, 101.2, 100.7, 100.99)
    assert signals(almost + NEAR + TOUCH + [TRIGGER] * 4, direction).empty


@BOTH
@pytest.mark.parametrize(("low", "expected"), [(100.09, 1), (100.11, 0)])
def test_touch_distance(direction: int, low: float, expected: int) -> None:
    touch = hour(100.6, 100.6, low, 100.2)
    assert len(signals(AWAY + NEAR + touch + [TRIGGER] + [FLAT] * 3, direction)) == expected


@BOTH
@pytest.mark.parametrize(("close", "expected"), [(99.51, 1), (99.49, 0)])
def test_close_too_far_past_the_anchor_cancels(
    direction: int, close: float, expected: int
) -> None:
    breach = hour(100.6, 100.6, 99.4, close)
    jump: Bar = (99.5, 101.0, 99.45, 100.9)
    assert len(signals(AWAY + NEAR + breach + [jump] + [FLAT] * 3, direction)) == expected


@BOTH
@pytest.mark.parametrize(
    "trigger",
    [
        (101.0, 101.1, 100.1, 100.9),  # not in the trade's direction
        (100.2, 101.0, 100.1, 100.6),  # equal to the previous high, not beyond it
    ],
)
def test_trigger_rules(direction: int, trigger: Bar) -> None:
    quiet: Bar = (100.4, 100.5, 100.3, 100.4)
    blocker: Bar = (100.4, 100.6, 100.3, 100.4)
    path = AWAY + NEAR + TOUCH + [blocker, trigger, quiet, quiet]
    assert signals(path, direction).empty


@BOTH
def test_second_signal_needs_price_to_move_away_again(direction: int) -> None:
    cycle = NEAR + TOUCH + [TRIGGER] + [FLAT] * 3
    quiet = [(100.4, 100.5, 100.3, 100.4)] * 4
    assert len(signals(AWAY + cycle + quiet + TOUCH + [TRIGGER] * 4, direction)) == 1
    again = signals(AWAY + cycle + AWAY + cycle, direction)
    assert list(again.index) == [row_time(12), row_time(28)]


@BOTH
def test_stop_uses_the_lowest_low_since_the_first_touch(direction: int) -> None:
    deeper = hour(100.2, 100.3, 99.7, 100.2)
    path = AWAY + NEAR + deeper + TOUCH + [TRIGGER] + [FLAT] * 3
    assert signals(path, direction)["stop"].iloc[0] == pytest.approx(mirrored(99.45, direction))
    dip: Bar = (100.2, 100.3, 99.6, 100.2)  # a 15m low after the touch
    path = AWAY + NEAR + TOUCH + [dip, TRIGGER] + [FLAT] * 2
    assert signals(path, direction)["stop"].iloc[0] == pytest.approx(mirrored(99.35, direction))


@BOTH
def test_blocked_trigger_does_not_use_up_the_pullback(direction: int) -> None:
    higher: Bar = (100.9, 101.5, 100.8, 101.2)
    path = AWAY + NEAR + TOUCH + [TRIGGER, higher] + [FLAT] * 2
    data = setup_input(path, direction, ema20=100.0, atr14=1.0)
    regime = data.regime.copy()
    regime.loc[row_time(12), "regime"] = int(Regime.RANGE)
    result = find_signals(A, EMA20, replace(data, regime=regime))
    assert list(result.index) == [row_time(13)]


@BOTH
@pytest.mark.parametrize(
    "regime", [r for r in Regime if r not in (Regime.TREND_UP, Regime.TREND_DOWN)]
)
def test_other_regimes_never_give_signals(direction: int, regime: Regime) -> None:
    path = AWAY + NEAR + TOUCH + [TRIGGER] * 4
    assert signals(path, direction, regime=regime).empty


def test_long_block_stops_longs_only() -> None:
    path = AWAY + NEAR + TOUCH + [TRIGGER] + [FLAT] * 3
    assert signals(path, LONG, longs_blocked=True).empty
    assert len(signals(path, SHORT, longs_blocked=True)) == 1


def test_missing_regime_means_no_signal() -> None:
    data = setup_input(AWAY + NEAR + TOUCH + [TRIGGER] * 4, ema20=100.0, atr14=1.0)
    assert find_signals(A, EMA20, replace(data, regime=data.regime.iloc[:5])).empty


@BOTH
def test_missing_hour_starts_over(direction: int) -> None:
    data = setup_input(
        AWAY + NEAR + TOUCH + [TRIGGER] + [FLAT] * 3, direction, ema20=100.0, atr14=1.0
    )
    assert len(find_signals(A, EMA20, data)) == 1
    data.tables["1h"].iloc[1] = np.nan
    assert find_signals(A, EMA20, data).empty


@pytest.mark.parametrize("missing", [9, 10, 11])
def test_missing_15m_bar_before_the_trigger_means_no_signal(missing: int) -> None:
    data = setup_input(AWAY + NEAR + TOUCH + [TRIGGER] + [FLAT] * 3, ema20=100.0, atr14=1.0)
    data.tables["15m"].iloc[missing, :5] = np.nan
    assert find_signals(A, EMA20, data).empty


@BOTH
def test_vwap_anchor_uses_the_swing_on_the_right_side(direction: int) -> None:
    data = setup_input(AWAY + NEAR + TOUCH + [TRIGGER] + [FLAT] * 3, direction, atr14=1.0)
    right, wrong = ("low", "high") if direction == LONG else ("high", "low")
    data.tables["15m"][f"vwap_from_{right}"] = 100.0
    data.tables["15m"][f"vwap_from_{wrong}"] = np.nan
    vwap = next(v for v in A.variants if v.rule == "vwap")
    assert len(find_signals(A, vwap, data)) == 1


@pytest.mark.parametrize(
    ("price", "stop", "atr", "direction", "valid"),
    [
        (100, 99.5, 1, LONG, True),
        (100, 99.51, 1, LONG, False),
        (100, 97.5, 1, LONG, True),
        (100, 97.49, 1, LONG, False),
        (100, 101, 1, LONG, False),
        (100, 101, 1, SHORT, True),
        (100, 99, 1, SHORT, False),
        (100, 99, 0, LONG, False),
        (100, 99, float("nan"), LONG, False),
        (float("nan"), 99, 1, LONG, False),
    ],
)
def test_stop_limits(price: float, stop: float, atr: float, direction: int, valid: bool) -> None:
    assert stop_is_valid(price, stop, atr, direction) is valid


def test_opposite_signals_at_the_same_time_cancel() -> None:
    def both(side, rule):  # noqa: ANN001, ANN202
        return [(5, side.direction * 99.0, 1.0)] + ([(6, 99.0, 1.0)] if side.direction == 1 else [])

    everything = frozenset({Regime.TREND_UP})
    strategy = replace(A, find=both, long_regimes=everything, short_regimes=everything)
    data = setup_input([FLAT] * 8, atr14=1.0)
    assert list(find_signals(strategy, EMA20, data).index) == [row_time(6)]


def test_strategies_cannot_allow_chaos_or_small_targets() -> None:
    with pytest.raises(ValueError, match="chaos"):
        replace(A, long_regimes=frozenset({Regime.CHAOS}))
    with pytest.raises(ValueError, match="1.5R"):
        replace(A, variants=(replace(EMA20, target_r=1.4),))
