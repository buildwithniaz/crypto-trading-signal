"""H3 and H3-fast: fixed rules, live signals and trailing stops."""

from datetime import timedelta
from typing import Any

import pytest
from bot_helpers import MINUTE, T0, make_signal
from bot_prices import FakeExchange
from test_bot_publisher import candidate
from test_bot_tracker import ENTRY, SECOND, World, make_plan, opened

from signalbot.bot.labels import LABEL, LabelGate
from signalbot.bot.model import MessageStatus, Status
from signalbot.bot.promotion import Setup
from signalbot.bot.publisher import RULES, make_plan as publisher_plan
from signalbot.bot.single import Plan, levels
from signalbot.config import load_config
from signalbot.scanner.live_strategies import H3, H3_FAST, TREND_STRATEGIES
from signalbot.setups import slow
from signalbot.version import rules_fingerprint

HOUR = timedelta(hours=1)
FOUR = timedelta(hours=4)
# T0 is 14:00 UTC. 4h boundaries are at 00, 04, 08, 12, 16 and 20 UTC.
BOUNDARY = T0 + 2 * HOUR


# --- the rules are exactly as pre-registered ---------------------------------


def test_h3_is_round_2s_variant_unchanged() -> None:
    original = next(v for v in slow.H3.variants if v.name == "60bar-5atr-top10")
    assert H3.variant == original
    assert H3.strategy.find is slow.find_trends
    assert (H3.top, H3.stop_atr, H3.trail_every) == (10, 5.0, FOUR)
    assert H3.variant.hold == timedelta(days=20)
    assert H3.variant.rule == "60-5"
    assert H3.extra_channel is None
    assert H3.strategy.long_regimes == H3.strategy.short_regimes == slow.REGIMES


def test_h3_fast_changes_only_the_channel_and_ranks() -> None:
    assert H3_FAST.name == "H3-fast"
    assert (H3_FAST.top, H3_FAST.stop_atr, H3_FAST.extra_channel) == (20, 5.0, 30)
    assert H3_FAST.variant.rule == "30-5"
    assert H3_FAST.variant.hold == H3.variant.hold
    assert H3_FAST.variant.trailing and H3.variant.trailing
    assert H3_FAST.strategy.find is H3.strategy.find
    assert H3_FAST.strategy.long_regimes == H3.strategy.long_regimes
    assert H3_FAST.trail_every == H3.trail_every


def test_live_rules_do_not_change_round_2s_code() -> None:
    """The research fingerprint from the H1/H3 report."""
    assert rules_fingerprint()[:12] == "00ef2dcc5b77"
    assert len(slow.H3.variants) == 4


def test_each_strategy_gets_its_planned_stop_rules() -> None:
    for name in ("H3", "H3-fast"):
        rules = RULES[name]
        assert (rules.min_stop_atr, rules.max_stop_atr) == (4.5, 5.5)
        assert (rules.trail_atr, rules.trail_every) == (5.0, FOUR)
        assert rules.trail_from_signal and rules.limited
        assert rules.stop_from_entry_atr is None
    assert set(TREND_STRATEGIES) == {"H3", "H3-fast"}


def test_a_trend_signal_has_no_target_and_a_20_day_limit() -> None:
    item = candidate(
        strategy="H3", variant="60bar-5atr-top10", stop=90.0, atr=2.0, target_r=None,
        timeframe="4h", time_limit=timedelta(days=20),
    )
    plan = publisher_plan(load_config().backtest, item)
    assert isinstance(plan, Plan)
    assert plan.target_r is None
    assert (plan.trail_atr, plan.trail_every) == (5.0, FOUR)
    text = "\n".join(levels(plan))
    assert "Target: none" in text
    assert "Trailing stop: 5 ATR behind the best 4h close" in text
    assert "Time limit: 480h after entry" in text
    # The stop must be within 0.5 ATR of 5 ATR.
    for stop, valid in ((90.5, True), (91.2, False), (88.8, False)):
        found = publisher_plan(load_config().backtest, item.__class__(**{**item.__dict__, "stop": stop}))
        assert isinstance(found, Plan) == valid, stop


def test_trend_signals_are_labelled() -> None:
    gate = LabelGate(load_config())
    for name, item in TREND_STRATEGIES.items():
        assert gate.needs_label(Setup(name, item.variant.name, "single"))
    assert LABEL.startswith("🔭")


# --- trailing stops -----------------------------------------------------------


def trend_plan(direction: int = 1, **changes: Any) -> Plan:
    """A 5 ATR trailing stop that moves every 4h. ATR is 2, so the stop is 10 away."""
    values: dict[str, Any] = {
        "stop": 100.0 - 10 * direction,
        "atr": 2.0,
        "min_stop_atr": 4.5,
        "max_stop_atr": 5.5,
        "target_r": None,
        "time_limit": timedelta(days=20),
        "trail_atr": 5.0,
        "trail_every": FOUR,
    }
    return make_plan(direction, **(values | changes))


@pytest.mark.parametrize("direction", [1, -1])
async def test_the_stop_follows_the_best_4h_close_and_never_moves_back(direction: int) -> None:
    world = await opened(trend_plan(direction))
    boundary = BOUNDARY
    up = 100 + 6 * direction
    world.exchange.set(boundary - MINUTE, open=100, close=up)  # closes at 18:00
    # A better close that isn't at a 4h boundary doesn't count.
    world.exchange.set(boundary - 2 * MINUTE, open=100, close=100 + 20 * direction)
    world.exchange.set(boundary, open=up)
    await world.run(ENTRY + 2 * MINUTE, boundary)
    assert world.state.stop == pytest.approx(up - 10 * direction)
    assert world.state.best_close == pytest.approx(direction * up)
    assert world.saved.status == Status.OPEN

    # A worse close at the next boundary leaves the stop where it is.
    later = boundary + FOUR
    world.exchange.set(later - MINUTE, open=100, close=100 - 3 * direction)
    world.exchange.saved.clear()
    await world.run(boundary + MINUTE, later)
    assert world.state.stop == pytest.approx(up - 10 * direction)


async def test_a_moved_stop_applies_only_from_the_next_minute() -> None:
    world = await opened(trend_plan())
    boundary = BOUNDARY
    # The boundary candle closes high but also trades below the new stop.
    world.exchange.set(boundary - MINUTE, open=100, high=106, low=95, close=106)
    world.exchange.set(boundary, open=97, low=95.5)
    await world.run(ENTRY + 2 * MINUTE, boundary)
    assert world.saved.status == Status.OPEN  # the old stop was 90
    assert world.state.stop == pytest.approx(96.0)
    saved = await world.tick(boundary + MINUTE + 10 * SECOND)
    assert saved.status == Status.CLOSED
    assert world.state.exit_reason == "stop"
    assert world.state.r_before_funding == pytest.approx(-4 / 10)


async def test_the_signal_close_counts_as_the_first_best_close() -> None:
    world = World(trend_plan(price=104.0, stop=94.0))
    world.exchange.set(ENTRY, open=104)
    world.finish_message(MessageStatus.SENT)
    await world.tick(ENTRY + MINUTE + 10 * SECOND)
    assert world.state.best_close == pytest.approx(104.0)
    boundary = BOUNDARY
    world.exchange.set(boundary - 2 * MINUTE, open=104, close=101)
    world.exchange.set(boundary - MINUTE, open=101, close=101)
    await world.run(ENTRY + 2 * MINUTE, boundary)
    assert world.state.best_close == pytest.approx(104.0)
    assert world.state.stop == pytest.approx(94.0)  # 104 - 10, not 101 - 10


async def test_untraded_boundaries_leave_the_stop_unchanged() -> None:
    world = await opened(trend_plan())
    boundary = BOUNDARY
    world.exchange.set(boundary - MINUTE, open=120, close=120, volume=0)
    await world.run(ENTRY + 2 * MINUTE, boundary)
    assert world.state.stop == pytest.approx(90.0)


async def test_a_trend_trade_ends_after_20_days() -> None:
    world = await opened(trend_plan(time_limit=timedelta(hours=2)))
    end = ENTRY + timedelta(hours=2)
    world.exchange.set(end, open=103)
    await world.run(ENTRY + 2 * MINUTE, end + MINUTE)
    assert world.saved.status == Status.CLOSED
    assert world.state.exit_reason == "time"
    assert world.state.r_before_funding == pytest.approx(0.3)


def test_old_signals_without_a_saved_stop_still_use_the_plan() -> None:
    plan = make_plan()
    assert plan.trail_atr is None
    assert plan.initial_stop(105.0) == plan.stop


# --- stops set at entry, and rebalance exits (used by T6) ---------------------


def t6_plan(direction: int = 1) -> Plan:
    return make_plan(
        direction,
        stop=100.0 - 5 * direction,
        atr=2.0,
        min_stop_atr=2.0,
        max_stop_atr=3.0,
        target_r=None,
        time_limit=None,
        trail_atr=2.5,
        trail_every=timedelta(hours=6),
        trail_from_signal=False,
        stop_from_entry_atr=2.5,
    )


@pytest.mark.parametrize("direction", [1, -1])
async def test_a_stop_set_at_entry_uses_the_actual_entry_price(direction: int) -> None:
    world = World(t6_plan(direction))
    world.exchange.set(ENTRY, open=100 + 2 * direction)
    world.finish_message(MessageStatus.SENT)
    await world.tick(ENTRY + MINUTE + 10 * SECOND)
    assert world.saved.status == Status.OPEN
    assert world.state.stop == pytest.approx(100 + 2 * direction - 5 * direction)
    assert world.state.best_close is None
    assert "Time limit: none" in world.updates[0]


async def test_a_requested_exit_happens_at_the_next_full_minute() -> None:
    world = await opened(t6_plan())
    request = ENTRY + 3 * MINUTE + 20 * SECOND
    state = world.state.model_copy(update={"exit_requested_at": request})
    world.store.change_signal(
        world.signal.id, Status.OPEN, Status.OPEN, state.model_dump(mode="json"), T0
    )
    world.exchange.set(ENTRY + 4 * MINUTE, open=101)
    await world.run(ENTRY + 2 * MINUTE, ENTRY + 4 * MINUTE)
    assert world.saved.status == Status.OPEN  # the minute it starts hasn't closed
    await world.run(ENTRY + 5 * MINUTE, ENTRY + 5 * MINUTE)
    assert world.saved.status == Status.CLOSED
    assert world.state.exit_reason == "rebalance"
    assert world.state.exit_time == ENTRY + 4 * MINUTE
    assert "Closed at the rebalance" in world.updates[-1]


def test_a_stop_set_at_entry_cannot_have_a_target() -> None:
    with pytest.raises(ValueError, match="target"):
        make_plan(stop_from_entry_atr=2.5, target_r=1.5)
    with pytest.raises(ValueError, match="both"):
        make_plan(trail_atr=2.5)


def test_the_test_exchange_is_unused_here() -> None:
    assert FakeExchange(T0).now == T0
    assert make_signal().setup.kind == "single"
