"""Entries, exits, recovery and results, using made-up prices."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from bot_helpers import COIN, MINUTE, T0, make_gate, make_signal, make_store
from bot_prices import FakeExchange, quarter

from signalbot.backtest.costs import MAX_SLIPPAGE
from signalbot.bot.labels import LABEL, has_label
from signalbot.bot.model import Message, MessageStatus, Signal, Status, StoredSignal
from signalbot.bot.prices import PriceFeed
from signalbot.bot.promotion import Setup
from signalbot.bot.single import Plan, State, headline, levels
from signalbot.bot.stats import results, stats_text
from signalbot.bot.store import Store
from signalbot.bot.templates import signal_message
from signalbot.bot.tracker import MAX_UNVERIFIED, SingleFollower, Tracker
from signalbot.config import load_config
from signalbot.exchange.client import FundingData, InvalidData

GATE = make_gate()
SECOND = timedelta(seconds=1)
HOUR = timedelta(hours=1)
# Sent 90 seconds after the signal, so entry is the minute that starts at 14:02.
SENT = T0 + 90 * SECOND
ENTRY = T0 + 2 * MINUTE


def make_plan(direction: int = 1, **changes: Any) -> Plan:
    """No costs unless a test adds them. The stop is 2 away, and the target is 3."""
    values: dict[str, Any] = {
        "direction": direction,
        "price": 100.0,
        "stop": 100.0 - 2 * direction,
        "target_r": 1.5,
        "time_limit": timedelta(hours=24),
        "atr": 2.0,
        "min_stop_atr": 0.5,
        "max_stop_atr": 2.5,
        "max_cost_r": 0.2,
        "expected_slippage": 0.0,
        "slippage_multiplier": 1.0,
        "taker_fee": 0.0,
        "target_fee": 0.0,
        "target_has_slippage": True,
    }
    return Plan(**(values | changes))


class World:
    """A signal, its tracker and a made-up exchange."""

    def __init__(self, plan: Plan | None = None, **signal: Any) -> None:
        self.store: Store = make_store()
        self.exchange = FakeExchange(SENT)
        self.plan = plan or make_plan()
        self.signal: Signal = make_signal(plan=self.plan.model_dump(mode="json"), **signal)
        message = signal_message(
            self.signal, headline(self.signal, self.plan), levels(self.plan)
        )
        assert self.store.add_signal(self.signal, Status.QUEUED, T0, message=message)
        self.message: Message = message
        self.restart()

    def restart(self) -> None:
        feed = PriceFeed(
            self.exchange, load_config().telegram, self.exchange.collected
        )
        follower = SingleFollower(
            self.store, GATE, feed, self.exchange, lambda: self.exchange.now
        )
        self.tracker = Tracker(
            self.store, GATE, {"single": follower}, lambda: self.exchange.now
        )

    def finish_message(self, status: MessageStatus, at: datetime = SENT) -> None:
        claimed = self.store.claim(self.message.key, at)
        assert claimed is not None
        self.store.finish(claimed, status, status, at, telegram_message_id=7)

    async def tick(self, at: datetime) -> StoredSignal:
        self.exchange.now = at
        await self.tracker.tick()
        return self.saved

    async def run(self, start: datetime, end: datetime) -> StoredSignal:
        """Check every minute, 10 seconds after it closes."""
        at = start
        while at <= end:
            await self.tick(at + 10 * SECOND)
            at += MINUTE
        return self.saved

    @property
    def saved(self) -> StoredSignal:
        stored = self.store.signal(self.signal.id)
        assert stored is not None
        return stored

    @property
    def state(self) -> State:
        return State.model_validate(self.saved.state)

    @property
    def updates(self) -> list[str]:
        texts = []
        for key in self.store.queued():
            stored = self.store.message(key)
            assert stored is not None
            assert has_label(stored.message.text)
            assert stored.message.reply_to == self.message.key
            texts.append(stored.message.text)
        return texts

    def titles(self) -> list[str]:
        return [text.split("\n")[1] for text in self.updates]


async def opened(plan: Plan | None = None, **signal: Any) -> World:
    world = World(plan, **signal)
    world.finish_message(MessageStatus.SENT)
    await world.tick(ENTRY + MINUTE + 10 * SECOND)
    assert world.saved.status == Status.OPEN
    return world


# --- delivery ----------------------------------------------------------------


async def test_nothing_is_tracked_until_it_is_sent() -> None:
    world = World()
    assert (await world.tick(ENTRY + MINUTE + 10 * SECOND)).status == Status.QUEUED
    assert world.exchange.requested == []


async def test_a_signal_with_unclear_delivery_is_cancelled() -> None:
    world = World()
    world.finish_message(MessageStatus.UNCONFIRMED)
    saved = await world.tick(SENT)
    assert saved.status == Status.CANCELLED
    assert world.titles() == ["❌ Cancelled before entry"]
    assert "didn't confirm" in world.updates[0]
    await world.tick(SENT + HOUR)
    assert len(world.updates) == 1


@pytest.mark.parametrize("status", [MessageStatus.EXPIRED, MessageStatus.FAILED])
async def test_a_signal_that_was_never_sent_has_no_updates(status: MessageStatus) -> None:
    world = World()
    world.store.give_up(world.message.key, status, T0)
    assert (await world.tick(SENT)).status == Status.NOT_SENT
    assert world.updates == []


# --- entry -------------------------------------------------------------------


async def test_entry_is_the_first_full_minute_after_delivery() -> None:
    world = World()
    world.exchange.set(T0 + MINUTE, open=99)  # before the first full minute
    world.exchange.set(ENTRY, open="100.5")
    world.finish_message(MessageStatus.SENT)
    assert (await world.tick(ENTRY + 30 * SECOND)).status == Status.WAITING
    assert (await world.tick(ENTRY + MINUTE + 10 * SECOND)).status == Status.OPEN
    assert world.state.entry_time == ENTRY
    assert world.state.entry_price == 100.5
    # The target uses the actual entry, not the signal's price.
    assert world.state.target == pytest.approx(100.5 + 1.5 * 2.5)
    assert "Final target: 104.250" in world.updates[0]
    event = world.store.events(world.signal.id)[0]
    assert (event.type, event.at, event.price) == ("entry", ENTRY, 100.5)
    assert event.source == "binanceusdm:rest 1m"


@pytest.mark.parametrize(
    ("price", "plan", "why"),
    [
        (98, make_plan(), "beyond the stop"),
        (97, make_plan(), "beyond the stop"),
        (98.5, make_plan(), "too close or too far"),
        (104, make_plan(), "too close or too far"),
        (100, make_plan(taker_fee=0.003), "costs are too high"),
        (102, make_plan(-1), "beyond the stop"),
        (100, make_plan(min_stop_atr=2.5, max_stop_atr=3.5), "too close or too far"),
    ],
)
async def test_an_entry_that_breaks_the_rules_is_cancelled(
    price: float, plan: Plan, why: str
) -> None:
    world = World(plan)
    world.exchange.set(ENTRY, open=price)
    world.finish_message(MessageStatus.SENT)
    assert (await world.tick(ENTRY + MINUTE + 10 * SECOND)).status == Status.CANCELLED
    assert why in world.updates[0]


async def test_an_entry_without_trading_is_cancelled() -> None:
    world = World()
    world.exchange.set(ENTRY, volume=0)
    world.finish_message(MessageStatus.SENT)
    assert (await world.tick(ENTRY + MINUTE + 10 * SECOND)).status == Status.CANCELLED


async def test_there_must_be_a_full_minute_left_in_the_window() -> None:
    world = World()
    world.finish_message(MessageStatus.SENT, T0 + 14 * MINUTE + SECOND)
    assert (await world.tick(T0 + 14 * MINUTE + 2 * SECOND)).status == Status.CANCELLED


@pytest.mark.parametrize("working", [True, False])
async def test_an_entry_that_cannot_be_verified_in_time_is_cancelled(working: bool) -> None:
    """Even if the price is found later, such as after the bot was off."""
    world = World()
    world.finish_message(MessageStatus.SENT)
    if working:
        for start in (T0, T0 + 15 * MINUTE):
            world.exchange.saved[start] = quarter(world.exchange, start)
    else:
        world.exchange.quoted = InvalidData("made up")
        assert (await world.tick(ENTRY + MINUTE + 10 * SECOND)).status == Status.WAITING
    saved = await world.tick(world.signal.valid_until + 3 * MINUTE + SECOND)
    assert saved.status == Status.CANCELLED
    assert saved.reason == "no verified entry price in time"


# --- exits -------------------------------------------------------------------


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize(
    ("candle", "reason", "result"),
    [
        # Each is (open, best, worst), as distances in the trade's direction.
        ((0, 3, 0), "target", 1.5),
        ((0, 2.9, -1.9), None, None),
        ((0, 0, -2), "stop", -1.0),
        ((0, 3, -2), "stop", -1.0),  # both in one candle: assume the stop came first
        ((-3, -3, -3), "stop", -1.5),  # opened past the stop, at a worse price
        ((4, 4, 4), "target", 1.5),  # opened past the target, but no better price
    ],
)
async def test_exits(
    direction: int, candle: tuple[float, float, float], reason: str | None, result: float | None
) -> None:
    world = await opened(make_plan(direction))
    open_, best, worst = (100 + direction * value for value in candle)
    world.exchange.set(
        ENTRY + MINUTE, open=open_, high=max(open_, best, worst), low=min(open_, best, worst)
    )
    world.exchange.quoted = None
    saved = await world.tick(ENTRY + 2 * MINUTE + 10 * SECOND)
    if reason is None:
        assert saved.status == Status.OPEN
        return
    # The last candle can be far from its neighbours, so check the saved result.
    assert saved.status == Status.CLOSED
    assert world.state.exit_reason == reason
    assert world.state.r_before_funding == pytest.approx(result)


async def test_the_entry_minute_can_also_reach_the_stop() -> None:
    world = World()
    world.exchange.set(ENTRY, open=100, low=98)
    world.finish_message(MessageStatus.SENT)
    assert (await world.tick(ENTRY + MINUTE + 10 * SECOND)).status == Status.CLOSED
    # Both updates are sent, in order.
    assert world.titles() == ["✅ Entry reached", "🛑 Stop reached"]


async def test_the_time_limit_uses_the_next_open() -> None:
    world = await opened(make_plan(time_limit=timedelta(minutes=5)))
    world.exchange.set(ENTRY + 5 * MINUTE, open=101, high=200, low=1)
    assert (await world.run(ENTRY + 2 * MINUTE, ENTRY + 5 * MINUTE)).status == Status.OPEN
    world.exchange.quoted = None
    saved = await world.tick(ENTRY + 6 * MINUTE + 10 * SECOND)
    assert saved.status == Status.CLOSED
    assert world.state.exit_reason == "time"
    assert world.state.exit_time == ENTRY + 5 * MINUTE
    assert world.state.r_before_funding == pytest.approx(0.5)


async def test_minutes_without_trading_cannot_fill_anything() -> None:
    world = await opened()
    world.exchange.set(ENTRY + MINUTE, open=90, volume=0)
    world.exchange.set(ENTRY + 2 * MINUTE, open=100)
    assert (await world.tick(ENTRY + 3 * MINUTE + 10 * SECOND)).status == Status.OPEN


async def test_costs_reduce_the_result() -> None:
    plan = make_plan(expected_slippage=0.0005, taker_fee=0.0005, target_fee=0.0005)
    world = await opened(plan)
    fill = 100 * 1.0005
    risk = fill - 98
    assert world.state.risk == pytest.approx(risk)
    world.exchange.set(ENTRY + MINUTE, open=100, low=98)
    await world.tick(ENTRY + 2 * MINUTE + 10 * SECOND)
    exit_fill = 98 * 0.9995
    expected = (exit_fill - fill - 0.0005 * (fill + exit_fill)) / risk
    assert world.state.r_before_funding == pytest.approx(expected)
    assert expected < -1


def test_slippage_is_limited_like_the_backtest() -> None:
    plan = make_plan(expected_slippage=0.4, slippage_multiplier=3)
    assert plan.fill_slippage == MAX_SLIPPAGE


async def test_a_signal_without_a_target_follows_only_its_stop_and_time_limit() -> None:
    """For future 4h signals. H1 has no target and a 3 ATR stop."""
    plan = make_plan(
        target_r=None, atr=2 / 3, min_stop_atr=2.5, max_stop_atr=3.5,
        time_limit=timedelta(hours=72),
    )
    setup = Setup("H1", "made-up", "single")
    world = await opened(plan, setup=setup, timeframe="4h")
    assert "Target: none" in world.updates[0]
    assert "Target: none" in world.message.text
    assert "Time limit: 72h after entry" in world.message.text
    world.exchange.set(ENTRY + MINUTE, open=100, high=100.9)
    world.exchange.set(ENTRY + 2 * MINUTE, open=100, low=98)
    assert (await world.tick(ENTRY + 2 * MINUTE + 10 * SECOND)).status == Status.OPEN
    assert (await world.tick(ENTRY + 3 * MINUTE + 10 * SECOND)).status == Status.CLOSED


# --- restarts and bad data ---------------------------------------------------


async def test_updates_are_never_repeated_after_a_restart() -> None:
    world = await opened()
    world.exchange.set(ENTRY + MINUTE, open=100, low=98)
    for _ in range(3):
        world.restart()
        await world.tick(ENTRY + 2 * MINUTE + 10 * SECOND)
    assert world.titles() == ["✅ Entry reached", "🛑 Stop reached"]
    assert [event.key for event in world.store.events(world.signal.id)] == ["entry", "exit"]


async def test_exits_while_the_bot_was_off_are_found_in_order_and_marked_late() -> None:
    world = await opened()
    world.exchange.set(T0 + 20 * MINUTE, open=100, low=98)  # first
    world.exchange.set(T0 + 40 * MINUTE, open=100, high=110)
    world.restart()
    later = T0 + HOUR + 30 * SECOND
    # There's no update until the collector's candles are there to compare.
    assert (await world.tick(later)).status == Status.OPEN
    for number in range(4):
        start = T0 + number * 15 * MINUTE
        world.exchange.saved[start] = quarter(world.exchange, start)
    assert (await world.tick(later)).status == Status.CLOSED
    assert world.state.exit_reason == "stop"
    text = world.updates[-1]
    assert text.startswith(f"{LABEL}\nLATE UPDATE: 🛑 Stop reached")
    assert "Time: 2026-12-10 14:21 UTC" in text
    assert "Verified: 2026-12-10 15:00 UTC" in text


async def test_an_unverified_stop_sends_no_update() -> None:
    world = await opened()
    world.exchange.set(ENTRY + MINUTE, open=100, low=1, close=50)
    world.exchange.quoted = InvalidData("made up")
    assert (await world.tick(ENTRY + 2 * MINUTE + 10 * SECOND)).status == Status.OPEN
    assert world.titles() == ["✅ Entry reached"]


async def test_a_result_that_cannot_be_verified_becomes_unresolved() -> None:
    world = await opened()
    world.exchange.missing.add(ENTRY + MINUTE)
    start = ENTRY + 2 * MINUTE + 10 * SECOND
    await world.tick(start)
    assert (await world.tick(start + MAX_UNVERIFIED - MINUTE)).status == Status.OPEN
    # Time when the bot was off doesn't count.
    world.restart()
    assert (await world.tick(start + 3 * MAX_UNVERIFIED)).status == Status.OPEN
    saved = await world.tick(start + 4 * MAX_UNVERIFIED)
    assert saved.status == Status.UNRESOLVED
    assert "its result is unknown" in world.updates[-1].lower()


async def test_one_broken_signal_does_not_stop_the_others() -> None:
    world = World()
    broken = make_signal(
        id="broken", subject="XRP/USDT:USDT", plan={}, decision_time=T0 - HOUR
    )
    unknown = make_signal(
        id="unknown", setup=Setup("H2b", "x", "portfolio"), decision_time=T0 - HOUR
    )
    for signal in (broken, unknown):
        world.store.add_signal(signal, Status.OPEN, T0)
    world.finish_message(MessageStatus.SENT)
    assert (await world.tick(ENTRY + MINUTE + 10 * SECOND)).status == Status.OPEN
    for signal in (broken, unknown):
        assert world.store.signal(signal.id).status == Status.OPEN  # type: ignore[union-attr]


# --- funding and stats -------------------------------------------------------


def settled(*items: tuple[datetime, str]) -> list[FundingData]:
    # A few milliseconds late, like the real ones.
    return [
        FundingData(time + timedelta(milliseconds=8), Decimal(rate)) for time, rate in items
    ]


@pytest.mark.parametrize(("direction", "funding_r"), [(1, -0.5), (-1, 0.5)])
async def test_funding_is_added_once_none_can_be_missing(
    direction: int, funding_r: float
) -> None:
    world = await opened(make_plan(direction))
    before, during, after = (T0.replace(hour=hour) for hour in (8, 16, 23))
    world.exchange.set(T0.replace(hour=17), open=100, high=103, low=97)
    quarters = int((T0.replace(hour=17, minute=15) - T0) / (15 * MINUTE))
    for number in range(quarters):
        start = T0 + number * 15 * MINUTE
        world.exchange.saved[start] = quarter(world.exchange, start)
    saved = await world.tick(T0.replace(hour=17, minute=15, second=30))
    assert saved.status == Status.CLOSED
    before_funding = world.state.r_before_funding
    assert before_funding is not None

    world.exchange.settled = settled((before, "0.5"), (during, "0.01"))
    await world.tick(T0.replace(hour=18))
    assert world.state.net_r is None  # another settlement could still be missing
    world.exchange.settled += settled((after, "0.5"))
    await world.tick(T0.replace(hour=23, minute=5))
    # One settlement of 1% at 100 costs or pays 1, which is 0.5R.
    assert world.state.funding_r == pytest.approx(funding_r)
    assert world.state.net_r == pytest.approx(before_funding + funding_r)
    # The result doesn't change later.
    world.exchange.settled = []
    await world.tick(T0 + timedelta(days=2))
    assert world.state.funding_r == pytest.approx(funding_r)


def test_funding_at_the_exact_entry_or_exit_only_counts_as_a_cost() -> None:
    from signalbot.bot.single import Settlement, with_funding

    plan = make_plan(1)
    state = State(
        sent_at=T0, next_minute=T0, entry_time=T0, exit_time=T0 + HOUR,
        exit_at_open=True, risk=2.0, r_before_funding=1.0,
    )
    for at in (T0, T0 + HOUR):
        assert with_funding(plan, state, [Settlement(at, 0.01, 100)]).net_r == 0.5
        assert with_funding(plan, state, [Settlement(at, -0.01, 100)]).net_r == 1.0
    # It was still open at the start of the minute that reached its stop.
    during = state.model_copy(update={"exit_at_open": False})
    assert with_funding(plan, during, [Settlement(T0 + HOUR, -0.01, 100)]).net_r == 1.5
    outside = [Settlement(T0 - HOUR, 1.0, 100), Settlement(T0 + 2 * HOUR, 1.0, 100)]
    assert with_funding(plan, state, outside).net_r == 1.0


def test_results_are_calculated_by_hand() -> None:
    found = results([1.5, -1.0, -1.0, 2.0])
    assert found.average_r == pytest.approx(0.375)
    assert found.profit_factor == pytest.approx(1.75)
    assert (found.trades, found.wins) == (4, 2)
    # The running total goes 1.5, 0.5, -0.5, 1.5, so the largest fall is 2R.
    assert found.drawdown_r == pytest.approx(2.0)
    assert results([]).average_r is None and results([]).drawdown_r is None
    assert results([1.0]).profit_factor is None
    assert results([-1.0]).profit_factor is None
    assert results([-1.0, -1.0]).drawdown_r == pytest.approx(2.0)


def closed(number: int, net: float | None, exit_minute: int = 0, **changes: Any) -> StoredSignal:
    state = State(
        sent_at=T0, next_minute=T0, entry_time=T0, exit_time=T0 + exit_minute * MINUTE,
        risk=1.0, entry_fill=100.0, r_before_funding=net or 0.0, net_r=net,
    )
    signal = make_signal(id=str(number), **changes)
    return StoredSignal(signal, Status.CLOSED, state.model_dump(mode="json"), None)


def test_stats_show_four_groups_for_each_strategy() -> None:
    h3 = {"setup": Setup("H3", "60bar-5atr-top10", "single")}
    signals = [
        closed(1, 1.5, 1, **h3), closed(2, -1.0, 2, **h3), closed(3, 2.0, 3, **h3),
        closed(4, -1.0, 4, **h3), closed(5, None, 5, **h3),
        closed(6, 50.0, labelled=False), closed(7, 50.0, setup=Setup("H2b", "x", "portfolio")),
    ]
    for number, status in enumerate((Status.UNRESOLVED, Status.CANCELLED), start=8):
        signals.append(StoredSignal(make_signal(id=str(number)), status, {}, None))
    decisions = {"1": "CONFIRM", "2": "VETO", "3": "CONFIRM", "4": None}
    text = stats_text(signals, decisions, {"done": 12, "missed": 3})
    assert "H3:" in text
    assert "  all: 4 closed · average +0.38R · profit factor 1.75 · 2 won · max drawdown 1.0R" in text
    assert "  confirmed: 2 closed · average +1.75R · profit factor n/a · 2 won · max drawdown 0.0R" in text
    assert "  vetoed: 1 closed · average -1.00R · profit factor n/a · 0 won · max drawdown 1.0R" in text
    assert "  no review: 1 closed · average -1.00R" in text
    assert "4 closed is too few to judge (at least 50 are needed)" in text
    assert "Awaiting funding: 1" in text
    assert "Unresolved: 1" in text and "Cancelled: 1" in text
    assert "4h closes: 12 done, 3 missed" in text
    assert "Don't use these to choose or change a strategy." in text
    assert "Not financial advice." in text
    assert "B-1h" not in text  # an unlabelled signal isn't counted
    assert "No closed signals yet." in stats_text([])


def test_t6_also_shows_its_portfolio_drawdown() -> None:
    t6 = {"setup": Setup("T6", "30d-2.5atr-top20", "single"), "plan": {"weight": 0.14}}
    signals = [closed(1, -1.0, 1, **t6), closed(2, -1.0, 2, **t6), closed(3, 2.0, 3, **t6)]
    text = stats_text(signals)
    # Risking 0.5% would need more than the 14% weight allows, so it risks
    # 14% x the 1% stop distance = 0.14% instead.
    share = min(0.005, 0.14 * 1.0 / 100.0)
    expected = 1 - (1 - share) ** 2
    assert f"  portfolio record max drawdown: {expected:.1%}" in text
    assert "portfolio record" not in stats_text([closed(4, 1.0, **{"setup": Setup("H3", "x", "single")})])
