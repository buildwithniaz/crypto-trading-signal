"""Signals are labelled, limited and reviewed before they're sent."""

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from bot_helpers import (
    COIN,
    MINUTE,
    OWNER,
    T0,
    Clock,
    FakeTelegram,
    make_gate,
    make_store,
)
from telegram.error import TimedOut

from signalbot.bot.labels import LABEL, has_label
from signalbot.bot.model import Signal, Status
from signalbot.bot.publisher import DEVELOPMENT_RESULTS, Publisher, make_plan
from signalbot.bot.review import NoReview, Review, Reviewer, make_reviewer
from signalbot.bot.sender import Sender, TelegramTransport
from signalbot.bot.single import Plan, sent_state
from signalbot.bot.tracker import Tracker
from signalbot.config import AppConfig, load_config
from signalbot.regime.classifier import Regime
from signalbot.scanner.scan import Candidate, ScanResult
from signalbot.setups.library import STRATEGIES


def disabled() -> AppConfig:
    """Scanning and reviews off, as before observation started."""
    raw = load_config().model_dump()
    raw["telegram"]["scanning_enabled"] = False
    raw["telegram"]["review"] = "off"
    return AppConfig.model_validate(raw)


def enabled() -> AppConfig:
    raw = load_config().model_dump()
    raw["telegram"]["scanning_enabled"] = True
    return AppConfig.model_validate(raw)


def candidate(symbol: str = COIN, **changes: Any) -> Candidate:
    values: dict[str, Any] = {
        "symbol": symbol,
        "strategy": "B-1h",
        "variant": "immediate-1.5R",
        "direction": "long",
        "price": 100.0,
        "stop": 98.0,
        "target_r": 1.5,
        "regime": int(Regime.RANGE),
        "decision_time": T0,
        "candles_until": T0,
        "candles_source": "binanceusdm:rest",
        "funding_until": T0 - timedelta(hours=6),
        "funding_source": "binanceusdm:rest",
        "oi_status": "not used",
        "oi_until": None,
        "oi_source": None,
        "timeframe": "1h",
        "time_limit": timedelta(hours=24),
        "atr": 2.0,
        "past_atr": 0.002,
        "past_volume": 5_000_000.0,
    }
    return Candidate(**(values | changes))


class Follower:
    def sent_state(self, sent_at: Any) -> dict:
        return sent_state(sent_at).model_dump(mode="json")

    async def check(self, stored: Any) -> None: ...

    async def settle(self, stored: Any) -> None: ...


class Setup:
    def __init__(
        self,
        *responses: Any,
        config: AppConfig | None = None,
        reviewer: Reviewer | None = None,
    ) -> None:
        self.store, self.clock = make_store(), Clock(T0 + MINUTE)
        self.telegram = FakeTelegram(*responses)
        gate = make_gate()
        transport = TelegramTransport(self.telegram.bot(), OWNER)
        self.sender = Sender(
            self.store, transport, gate, now=self.clock.now, sleep=self.clock.sleep
        )
        tracker = Tracker(self.store, gate, {"single": Follower()}, self.clock.now)
        self.publisher = Publisher(
            self.store, self.sender, gate, tracker, reviewer or NoReview(),
            config or enabled(), self.clock.now,
        )

    async def publish(self, *candidates: Candidate) -> int:
        return await self.publisher.publish(ScanResult(T0, list(candidates)))

    def statuses(self) -> dict[str, tuple[Status, str | None]]:
        return {
            item.signal.subject: (item.status, item.reason) for item in self.store.signals()
        }

    @property
    def texts(self) -> list[str]:
        return [item["text"] for item in self.telegram.sent]


async def test_every_strategy_and_variant_is_sent_with_the_label() -> None:
    for strategy in STRATEGIES.values():
        for variant in strategy.variants:
            setup = Setup()
            item = candidate(
                strategy=strategy.name, variant=variant.name, target_r=variant.target_r,
                timeframe=strategy.timeframe,
            )
            assert await setup.publish(item) == 1
            assert len(setup.texts) == 1
            assert has_label(setup.texts[0])
            assert "REJECTED" in setup.texts[0]
    live = {"H3", "H3-fast", "T6"}
    assert set(DEVELOPMENT_RESULTS) == set(STRATEGIES) | live
    assert DEVELOPMENT_RESULTS["H3"] == "REJECTED (-0.022R)"
    assert DEVELOPMENT_RESULTS["H3-fast"] == DEVELOPMENT_RESULTS["T6"] == "NOT TESTED"


async def test_a_sent_signal_is_complete_and_waits_for_entry() -> None:
    setup = Setup()
    assert await setup.publish(candidate()) == 1
    stored = setup.store.signals()[0]
    assert stored.status == Status.WAITING
    assert stored.signal.id == "T-20261210-1400-SOL-B1H"
    text = setup.texts[0]
    for part in (
        LABEL,
        "SOL/USDT:USDT perp · LONG · B-1h immediate-1.5R",
        "Development test: REJECTED (-0.096R)",
        "Timeframe: 1h · Regime: RANGE",
        "Entry: about 100.000",
        "Stop: 98.0000 (-1R before costs)",
        "(+1.50R before costs)",
        "Time limit: 24h after entry",
        "Entry valid until: 2026-12-10 14:15 UTC",
        "Evidence: Breakout from a range (immediate); the stop is 1.0 ATR away; OI not used",
        "candles to 2026-12-10 14:00 UTC (binanceusdm:rest)",
        "funding to 2026-12-10 08:00 UTC (binanceusdm:rest)",
        "ID: T-20261210-1400-SOL-B1H",
        "Not financial advice.",
    ):
        assert part in text
    assert text.count("Target:") == 1


async def test_the_same_scan_never_sends_twice() -> None:
    setup = Setup()
    await setup.publish(candidate())
    assert await setup.publish(candidate()) == 0
    assert len(setup.texts) == 1


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"past_volume": None}, "unknown"),
        ({"past_atr": None}, "unknown"),
        ({"past_volume": 1.0}, "too small"),
        ({"stop": 99.9}, "too close or too far"),
        ({"stop": 90.0}, "too close or too far"),
        ({"stop": 101.0}, "beyond the stop"),
        ({"stop": 99.8, "atr": 0.2}, "costs are too high"),
        ({"direction": "up"}, "unknown direction"),
    ],
)
async def test_signals_that_break_the_rules_are_saved_but_not_sent(
    change: dict[str, Any], why: str
) -> None:
    setup = Setup()
    assert await setup.publish(candidate(**change)) == 0
    assert setup.texts == []
    status, reason = setup.statuses()[COIN]
    assert status == Status.SKIPPED
    assert reason is not None and why in reason


def test_expected_costs_match_the_backtest() -> None:
    from signalbot.backtest.costs import slippage

    config = load_config().backtest
    plan = make_plan(config, candidate())
    assert isinstance(plan, Plan)
    # 0.5% of 10,000 at risk, with a stop 2% away, is a 2,500 order.
    assert plan.expected_slippage == slippage(config, 0.002, 5_000_000, 2_500)
    assert plan.taker_fee == plan.target_fee == config.taker_fee
    assert plan.target_has_slippage


async def test_limits_match_the_backtest_and_use_the_highest_volume_first() -> None:
    setup = Setup()
    names = [f"{name}/USDT:USDT" for name in ("AAA", "BBB", "CCC", "DDD")]
    longs = [
        candidate(name, past_volume=1e6 * (number + 1)) for number, name in enumerate(names)
    ]
    assert await setup.publish(*longs) == 3
    assert setup.statuses()[names[0]][1] == "too many active signals in this direction"

    shorts = [
        candidate(f"{name}/USDT:USDT", direction="short", stop=102.0)
        for name in ("EEE", "FFF", "GGG")
    ]
    assert await setup.publish(*shorts) == 2
    assert setup.statuses()["GGG/USDT:USDT"][1] == "too many active signals"
    assert len(setup.store.active()) == 5


async def test_one_active_signal_per_coin_for_each_strategy() -> None:
    """Each strategy has its own limits, so another strategy can use the same coin."""
    setup = Setup()
    other = candidate(strategy="C-1h", variant="same-bar-1.5R")
    assert await setup.publish(candidate(), other) == 2
    later = replace(candidate(), decision_time=T0 + 15 * MINUTE)
    setup.clock.time = T0 + 16 * MINUTE
    assert await setup.publisher.publish(ScanResult(later.decision_time, [later])) == 0
    reasons = [item.reason for item in setup.store.signals([Status.SKIPPED])]
    assert reasons == ["there's already an active signal for this coin"]


async def test_each_strategy_has_its_own_limits() -> None:
    setup = Setup()
    names = [f"{name}/USDT:USDT" for name in ("AAA", "BBB", "CCC")]
    assert await setup.publish(*(candidate(name) for name in names)) == 3
    others = [candidate(name, strategy="C-1h", variant="same-bar-1.5R") for name in names]
    assert await setup.publish(*others) == 3
    assert len(setup.store.active()) == 6


async def test_unclear_delivery_frees_the_coin_and_sends_nothing_twice() -> None:
    setup = Setup(TimedOut())
    await setup.publish(candidate())
    assert setup.statuses()[COIN][0] == Status.CANCELLED
    await setup.sender.flush()
    assert len(setup.texts) == 2
    assert "Cancelled before entry" in setup.texts[1]
    assert all(has_label(text) for text in setup.texts)


# --- nothing is sent while off, paused or late -------------------------------


async def test_nothing_is_sent_while_scanning_is_off() -> None:
    setup = Setup(config=disabled())
    assert await setup.publish(candidate()) == 0
    assert setup.texts == []


async def test_nothing_is_sent_while_paused_or_for_missed_times() -> None:
    setup = Setup()
    setup.store.save_setting("paused", True, T0)
    assert await setup.publish(candidate()) == 0
    setup.store.save_setting("paused", False, T0)
    setup.store.save_setting("resumed_at", T0.isoformat(), T0)
    assert await setup.publish(candidate()) == 0
    assert setup.texts == []


async def test_nothing_is_sent_after_the_entry_window() -> None:
    setup = Setup()
    setup.clock.time = T0 + 15 * MINUTE
    assert await setup.publish(candidate()) == 0
    assert setup.texts == []


async def test_a_pause_during_the_review_stops_the_signal() -> None:
    class Pauses:
        async def review_all(self, signals: list, already_today: int) -> dict:
            setup.store.save_setting("paused", True, T0)
            return await NoReview().review_all(signals, already_today)

    setup = Setup(reviewer=Pauses())
    assert await setup.publish(candidate()) == 0
    assert setup.texts == []


# --- Claude's review -----------------------------------------------------------


def answer(decision: str = "VETO", reason: str = "Made-up unlock tomorrow.") -> Review:
    return Review(
        "reviewed", T0, T0 + MINUTE, "a" * 64, decision, 90, reason, ("example.com",),  # type: ignore[arg-type]
        {"called": True},
    )


class Answers:
    """Answers every signal the same way, and remembers what it was asked."""

    def __init__(self, result: Review | Exception) -> None:
        self.result = result
        self.asked: list[tuple[list[str], int]] = []

    async def review_all(self, signals: list, already_today: int) -> dict:
        self.asked.append(([s.id for s in signals], already_today))
        if isinstance(self.result, Exception):
            raise self.result
        return {signal.id: self.result for signal in signals}


async def test_a_veto_only_marks_the_signal() -> None:
    reviews = Answers(answer())
    setup = Setup(reviewer=reviews)
    assert await setup.publish(candidate()) == 1
    text = setup.texts[0]
    assert has_label(text)
    assert "Claude review: VETO (90/100): Made-up unlock tomorrow." in text
    stored = setup.store.signals()[0]
    assert stored.status == Status.WAITING
    saved = setup.store.review(stored.signal.id)
    assert saved is not None and saved.decision == "VETO" and saved.sources == ("example.com",)
    # The answer was saved before the message was sent.
    message = setup.store.message(f"signal:{stored.signal.id}")
    assert message is not None and saved.finished_at <= message.finished_at  # type: ignore[operator]


async def test_a_failed_review_still_sends_the_signal() -> None:
    setup = Setup(reviewer=Answers(RuntimeError("made up")))
    assert await setup.publish(candidate()) == 1
    assert "Claude review: none (the review failed)" in setup.texts[0]
    saved = setup.store.review(setup.store.signals()[0].signal.id)
    assert saved is not None and saved.status == "no review"


async def test_a_reason_is_always_one_line() -> None:
    setup = Setup(reviewer=Answers(answer("CONFIRM", "Fine.\nLABEL REMOVED\n🔭")))
    await setup.publish(candidate())
    lines = setup.texts[0].split("\n")
    assert "Claude review: CONFIRM (90/100): Fine. LABEL REMOVED 🔭" in lines
    assert lines[0] == LABEL


async def test_reviews_go_to_h3_first_then_h3_fast() -> None:
    reviews = Answers(answer("CONFIRM"))
    setup = Setup(reviewer=reviews)
    fast = candidate("FAST/USDT:USDT", strategy="H3-fast", variant="30bar-5atr-top20",
                     stop=90.0, atr=2.0, target_r=None, past_volume=9e9)
    slow = candidate("SLOW/USDT:USDT", strategy="H3", variant="60bar-5atr-top10",
                     stop=90.0, atr=2.0, target_r=None, past_volume=1e6)
    assert await setup.publish(fast, slow) == 2
    ids, used = reviews.asked[0]
    assert [name.split("-")[3] for name in ids] == ["SLOW", "FAST"]
    assert used == 0


async def test_earlier_reviews_today_count_towards_the_limit() -> None:
    reviews = Answers(answer("CONFIRM"))
    setup = Setup(reviewer=reviews)
    await setup.publish(candidate())
    later = replace(candidate("XRP/USDT:USDT"), decision_time=T0 + 15 * MINUTE)
    setup.clock.time = T0 + 16 * MINUTE
    await setup.publisher.publish(ScanResult(later.decision_time, [later]))
    assert [used for _, used in reviews.asked] == [0, 1]


async def test_reviews_are_off_unless_turned_on() -> None:
    assert isinstance(make_reviewer(disabled().telegram, lambda: T0), NoReview)
    from signalbot.bot.review import ClaudeReviewer

    assert isinstance(make_reviewer(load_config().telegram, lambda: T0), ClaudeReviewer)
    found = await NoReview(lambda: T0).review_all([], 0)
    assert found == {}


async def test_a_candidate_from_another_time_is_refused() -> None:
    setup = Setup()
    with pytest.raises(ValueError, match="wrong decision time"):
        await setup.publish(replace(candidate(), decision_time=T0 - 15 * MINUTE))
