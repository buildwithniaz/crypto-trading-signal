"""T6's weekly rebalance: new, continuing and closing positions."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from bot_helpers import OWNER, Clock, FakeTelegram, make_gate, make_store
from telegram.error import TimedOut
from test_bot_publisher import Follower, candidate, enabled

from signalbot.bot.labels import LABEL, has_label
from signalbot.bot.model import MessageStatus, Status
from signalbot.bot.publisher import Publisher
from signalbot.bot.review import NoReview
from signalbot.bot.sender import Sender, TelegramTransport
from signalbot.bot.single import Plan, State
from signalbot.bot.tracker import Tracker
from signalbot.bot.templates import original_key
from signalbot.scanner.scan import Candidate, ScanResult

MONDAY = datetime(2026, 12, 14, tzinfo=UTC)
WEEK = timedelta(days=7)
MINUTE = timedelta(minutes=1)
KEY = "rebalance:T6:20261214-0000"


def pick(name: str, direction: str = "long", rank: int = 1, at: datetime = MONDAY) -> Candidate:
    sign = 1 if direction == "long" else -1
    return replace(
        candidate(f"{name}/USDT:USDT"),
        strategy="T6",
        variant="30d-2.5atr-top20",
        direction=direction,
        price=100.0,
        stop=100.0 - sign * 5.0,
        atr=2.0,
        target_r=None,
        regime=0,
        timeframe="6h",
        time_limit=None,
        decision_time=at,
        candles_until=at,
        funding_until=at - timedelta(hours=6),
        weight=0.14 if direction == "long" else 0.1,
        rank=rank,
        score=0.2 * sign,
    )


class Bot:
    def __init__(self, *responses: object) -> None:
        self.store, self.clock = make_store(), Clock(MONDAY + MINUTE)
        self.telegram = FakeTelegram(*responses)
        gate = make_gate()
        transport = TelegramTransport(self.telegram.bot(), OWNER)
        self.sender = Sender(
            self.store, transport, gate, now=self.clock.now, sleep=self.clock.sleep
        )
        tracker = Tracker(self.store, gate, {"single": Follower()}, self.clock.now)
        self.publisher = Publisher(
            self.store, self.sender, gate, tracker, NoReview(), enabled(), self.clock.now
        )

    async def rebalance(self, *picks: Candidate, at: datetime = MONDAY) -> int:
        self.clock.time = at + MINUTE
        return await self.publisher.publish(ScanResult(at, list(picks)))

    def held(self) -> dict[str, tuple[Status, str]]:
        return {
            item.signal.subject.split("/")[0]: (
                item.status, "long" if Plan.model_validate(item.signal.plan).direction > 0 else "short"
            )
            for item in self.store.active()
        }

    @property
    def texts(self) -> list[str]:
        return [item["text"] for item in self.telegram.sent]


async def test_a_rebalance_sends_one_labelled_message_for_all_new_positions() -> None:
    bot = Bot()
    longs = [pick(f"L{i}", rank=i) for i in range(1, 6)]
    shorts = [pick(f"S{i}", "short", rank=10 + i) for i in range(1, 4)]
    assert await bot.rebalance(*longs, *shorts) == 8
    # T6 limits itself, so all 8 positions are allowed.
    assert len(bot.held()) == 8
    assert all(status == Status.WAITING for status, _ in bot.held().values())
    assert len(bot.texts) == 1
    text = bot.texts[0]
    assert has_label(text)
    for part in (
        "T6 weekly rebalance · 6h trend portfolio (30d-2.5atr-top20)",
        "Observation only: no buying or selling, and no real money.",
        "Development test: NOT TESTED",
        "Rebalance: 2026-12-14 00:00 UTC",
        "until 2026-12-14 00:15 UTC",
        "LONG L1 · weight 14% · 30-day momentum +20.0%",
        "SHORT S1 · weight 10% · 30-day momentum -20.0%",
        "Continuing: none",
        "Closing at the next full minute: none",
        "Not financial advice.",
    ):
        assert part in text, part
    for item in bot.store.active():
        assert original_key(item.signal) == KEY
        assert item.signal.labelled
        plan = Plan.model_validate(item.signal.plan)
        assert (plan.stop_from_entry_atr, plan.trail_atr, plan.trail_from_signal) == (2.5, 2.5, False)
        assert plan.trail_every == timedelta(hours=6)
        assert plan.time_limit is None and plan.target_r is None
        assert plan.weight in (0.14, 0.1)
        assert item.signal.regime == "not used"


async def test_the_same_rebalance_is_only_sent_once() -> None:
    bot = Bot()
    await bot.rebalance(pick("A"))
    assert await bot.rebalance(pick("A")) == 0
    assert len(bot.texts) == 1


async def test_picked_again_continues_and_dropped_coins_close() -> None:
    bot = Bot()
    await bot.rebalance(pick("KEEP"), pick("DROP"), pick("FLIP"))
    for item in bot.store.active():
        state = State(sent_at=MONDAY, next_minute=MONDAY, entry_time=MONDAY, entry_price=100.0,
                      entry_fill=100.0, risk=5.0, stop=95.0, last_traded=MONDAY)
        bot.store.change_signal(
            item.signal.id, item.status, Status.OPEN, state.model_dump(mode="json"), MONDAY
        )
    later = MONDAY + WEEK
    assert await bot.rebalance(
        pick("KEEP", at=later), pick("FLIP", "short", at=later), pick("NEW", at=later), at=later
    ) == 1
    text = bot.texts[-1]
    assert "Continuing: LONG KEEP" in text
    assert "Closing at the next full minute: LONG DROP" in text and "LONG FLIP" in text
    assert "FLIP: its previous position is still closing" in text
    assert "LONG NEW" in text
    sent = bot.store.message("rebalance:T6:20261221-0000")
    assert sent is not None and sent.status == MessageStatus.SENT
    for item in bot.store.active():
        coin = item.signal.subject.split("/")[0]
        asked = State.model_validate(item.state).exit_requested_at if item.state else None
        assert (asked == sent.finished_at) == (coin in ("DROP", "FLIP")), coin


async def test_nothing_happens_outside_a_rebalance_or_while_paused() -> None:
    bot = Bot()
    tuesday = MONDAY + timedelta(days=1)
    assert await bot.rebalance(pick("A", at=tuesday), at=tuesday) == 0
    bot.store.save_setting("paused", True, MONDAY)
    assert await bot.rebalance(pick("A")) == 0
    assert bot.texts == [] and bot.held() == {}


async def test_a_stale_watchlist_skips_the_rebalance_and_keeps_positions() -> None:
    bot = Bot()
    bot.clock.time = MONDAY + MINUTE
    result = ScanResult(MONDAY, [pick("A")], {"all": "the watchlist is old"})
    assert await bot.publisher.publish(result) == 0
    assert bot.texts == []


async def test_a_rebalance_with_unclear_delivery_cancels_its_new_positions() -> None:
    bot = Bot(TimedOut())
    await bot.rebalance(pick("A"), pick("B"))
    statuses = {item.signal.subject: item.status for item in bot.store.signals()}
    assert set(statuses.values()) == {Status.CANCELLED}
    await bot.sender.flush()
    assert all(has_label(text) for text in bot.texts)
    assert sum("Cancelled before entry" in text for text in bot.texts) == 2


async def test_rule_breaking_picks_are_left_out_and_listed() -> None:
    bot = Bot()
    bad = replace(pick("BAD"), stop=99.9)  # unused for T6, but its ATR check uses 2.5 ATR
    tiny = replace(pick("TINY"), past_volume=1.0)
    assert await bot.rebalance(pick("OK"), bad, tiny) == 2
    assert "TINY: its order would be too small" in bot.texts[0]
    assert LABEL in bot.texts[0]
