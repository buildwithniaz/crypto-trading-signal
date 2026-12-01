"""One-coin signals: their message, entry, exits and result.

This follows the backtester's rules as closely as live data allows. The
differences are that entry is the first full minute after delivery, and
slippage is estimated when the signal is made.

There's no I/O here, so every rule can be tested with made-up candles.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from signalbot.backtest.costs import MAX_SLIPPAGE
from signalbot.bot.model import Event, Signal, Status
from signalbot.bot.prices import MINUTE, Minutes
from signalbot.bot.templates import duration_text, price_text, r_text, time_text
from signalbot.exchange.client import CandleData
from signalbot.timeutils import ceil_time

KIND = "single"
# How long after the entry window an entry can still be verified.
ENTRY_GRACE = timedelta(minutes=3)
# After this long without trading, the result can't be known.
HALT = timedelta(hours=24)


class Plan(BaseModel):
    """Fixed when the signal is made. Nothing here depends on the timeframe."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    direction: Literal[1, -1]
    price: float = Field(gt=0)  # the signal bar's close, not the entry price
    stop: float = Field(gt=0)
    target_r: float | None = Field(default=None, gt=0)  # None means no target
    time_limit: timedelta = Field(gt=timedelta())
    atr: float = Field(gt=0)
    # Each strategy has its own limits for how far away its stop can be.
    min_stop_atr: float = Field(gt=0)
    max_stop_atr: float = Field(gt=0)
    max_cost_r: float = Field(gt=0)
    expected_slippage: float = Field(ge=0)  # a share of price, for each fill
    slippage_multiplier: float = Field(ge=1)
    taker_fee: float = Field(ge=0)
    target_fee: float = Field(ge=0)
    target_has_slippage: bool

    @property
    def fill_slippage(self) -> float:
        return min(self.expected_slippage * self.slippage_multiplier, MAX_SLIPPAGE)

    def distance(self, price: float) -> float:
        """From the likely fill to the stop. This is 1R."""
        likely_fill = price * (1 + self.direction * self.expected_slippage)
        return self.direction * (likely_fill - self.stop)

    def entry_problem(self, price: float) -> str | None:
        """Why this price can't be entered. These are the backtest's rules."""
        if self.direction * (price - self.stop) <= 0:
            return "the price is beyond the stop"
        distance = self.distance(price)
        if not self.min_stop_atr * self.atr <= distance <= self.max_stop_atr * self.atr:
            return "the stop is too close or too far"
        if 2 * (self.expected_slippage + self.taker_fee) * price > self.max_cost_r * distance:
            return "the costs are too high"
        return None

    def fill(self, price: float) -> float:
        return price * (1 + self.direction * self.fill_slippage)

    def target(self, entry_fill: float) -> float | None:
        if self.target_r is None:
            return None
        distance = self.direction * (entry_fill - self.stop)
        return entry_fill + self.direction * self.target_r * distance


class State(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sent_at: AwareDatetime
    next_minute: AwareDatetime  # the first candle that hasn't been checked yet
    entry_time: AwareDatetime | None = None
    entry_price: float | None = None  # before slippage
    entry_fill: float | None = None
    risk: float | None = None  # 1R, as a price distance
    target: float | None = None
    last_traded: AwareDatetime | None = None
    exit_time: AwareDatetime | None = None  # the open of the exit candle
    exit_at_open: bool = False
    exit_reason: str | None = None
    r_before_funding: float | None = None
    funding_r: float | None = None
    net_r: float | None = None


def sent_state(sent_at: datetime) -> State:
    """Entry is the first full minute after delivery."""
    return State(sent_at=sent_at, next_minute=ceil_time(sent_at, MINUTE))


@dataclass(frozen=True)
class Update:
    event: Event
    title: str
    lines: tuple[str, ...]


@dataclass(frozen=True)
class Step:
    status: Status
    state: State
    updates: list[Update] = field(default_factory=list)
    reason: str | None = None


def coin_name(symbol: str) -> str:
    return symbol.split("/")[0]


def headline(signal: Signal, plan: Plan) -> str:
    side = "LONG" if plan.direction > 0 else "SHORT"
    setup = signal.setup
    return f"{signal.subject} perp · {side} · {setup.strategy} {setup.variant}"


def levels(plan: Plan) -> list[str]:
    """The entry and target are estimates until the entry is confirmed."""
    lines = [
        f"Entry: about {price_text(plan.price)} (first full minute after this message)",
        f"Stop: {price_text(plan.stop)} (-1R before costs)",
    ]
    target = plan.target(plan.fill(plan.price))
    if target is not None and plan.target_r is not None:
        lines.append(
            f"Target: about {price_text(target)} ({r_text(plan.target_r)} before costs), "
            "final once entered"
        )
    else:
        lines.append("Target: none")
    lines.append(f"Time limit: {duration_text(plan.time_limit)} after entry")
    return lines


def advance(
    signal: Signal, plan: Plan, status: Status, state: State, minutes: Minutes
) -> Step:
    """Apply newly verified candles, in order. The first must be `next_minute`."""
    candles = minutes.candles
    if candles and candles[0].timestamp != state.next_minute:
        raise ValueError("candles must start at the next unchecked minute")
    if status == Status.WAITING:
        return _enter(signal, plan, state, minutes)
    if status != Status.OPEN:
        raise ValueError(f"a {status} signal can't change")
    return _follow(plan, state, candles, minutes)


def cancelled(state: State, why: str, now: datetime) -> Step:
    event = Event("cancelled", "cancelled", now, now)
    update = Update(event, "❌ Cancelled before entry", (f"Reason: {why}",))
    return Step(Status.CANCELLED, state, [update], why)


def unresolved(state: State, why: str, now: datetime) -> Step:
    event = Event("unresolved", "unresolved", now, now)
    lines = (f"Reason: {why}", "Its result is unknown, so it isn't in the averages.")
    return Step(Status.UNRESOLVED, state, [Update(event, "❓ Unresolved", lines)], why)


def _enter(signal: Signal, plan: Plan, state: State, minutes: Minutes) -> Step:
    known_at = minutes.known_at
    if state.next_minute >= signal.valid_until:
        return cancelled(state, "there's no full minute left in the entry window", known_at)
    # Even if a price from back then is found now, it's too late to act on.
    if known_at > signal.valid_until + ENTRY_GRACE:
        return cancelled(state, "no verified entry price in time", known_at)
    if not minutes.candles:
        return Step(Status.WAITING, state)

    first = minutes.candles[0]
    price = float(first.open)
    problem = "there's no trading" if first.volume <= 0 else plan.entry_problem(price)
    if problem:
        return cancelled(state, problem, known_at)

    fill = plan.fill(price)
    target = plan.target(fill)
    entered = state.model_copy(
        update={
            "entry_time": first.timestamp,
            "entry_price": price,
            "entry_fill": fill,
            "risk": plan.distance(price),
            "target": target,
            "last_traded": first.timestamp,
        }
    )
    event = Event(
        "entry", "entry", first.timestamp, known_at, price, minutes.source,
        {"fill": fill, "target": target},
    )
    lines = [
        f"Entry: {price_text(price)} (estimated fill {price_text(fill)})",
        f"Stop: {price_text(plan.stop)}",
        f"Final target: {price_text(target)}" if target is not None else "Target: none",
        f"Time limit: {time_text(first.timestamp + plan.time_limit)}",
    ]
    # The entry candle can also reach the stop or target.
    step = _follow(plan, entered, minutes.candles, minutes)
    return Step(
        step.status,
        step.state,
        [Update(event, "✅ Entry reached", tuple(lines)), *step.updates],
        step.reason,
    )


def _follow(
    plan: Plan, state: State, candles: Sequence[CandleData], minutes: Minutes
) -> Step:
    assert state.entry_time is not None
    side, stop, target = plan.direction, plan.stop, state.target
    time_limit = state.entry_time + plan.time_limit
    for candle in candles:
        time = candle.timestamp
        assert state.last_traded is not None
        if candle.volume <= 0:
            # Nothing could be filled. The backtester skips these too.
            state = state.model_copy(update={"next_minute": time + MINUTE})
            if time + MINUTE - state.last_traded >= HALT:
                return unresolved(state, "trading stopped for 24 hours", minutes.known_at)
            continue
        state = state.model_copy(
            update={"next_minute": time + MINUTE, "last_traded": time}
        )
        open_ = float(candle.open)
        worst = float(candle.low if side > 0 else candle.high)
        best = float(candle.high if side > 0 else candle.low)
        if time >= time_limit:
            return _exit(plan, state, minutes, time, open_, "time", at_open=True)
        if side * (open_ - stop) <= 0:
            # It opened beyond the stop, so the price is worse than the stop.
            return _exit(plan, state, minutes, time, open_, "stop", at_open=True)
        if side * (worst - stop) <= 0:
            # If both were reached, nobody can tell which came first.
            return _exit(plan, state, minutes, time, stop, "stop", at_open=False)
        if target is not None and side * (best - target) >= 0:
            return _exit(plan, state, minutes, time, target, "target", at_open=False)
    return Step(Status.OPEN, state)


TITLES = {
    "stop": "🛑 Stop reached",
    "target": "🎯 Target reached",
    "time": "⏱ Time limit reached",
}


def _exit(
    plan: Plan,
    state: State,
    minutes: Minutes,
    time: datetime,
    price: float,
    reason: str,
    *,
    at_open: bool,
) -> Step:
    assert state.entry_fill is not None and state.risk is not None
    at_target = reason == "target"
    slippage = plan.fill_slippage if not at_target or plan.target_has_slippage else 0.0
    fill = price * (1 - plan.direction * slippage)
    fees = state.entry_fill * plan.taker_fee
    fees += fill * (plan.target_fee if at_target else plan.taker_fee)
    result = (plan.direction * (fill - state.entry_fill) - fees) / state.risk
    closed = state.model_copy(
        update={
            "exit_time": time,
            "exit_at_open": at_open,
            "exit_reason": reason,
            "r_before_funding": result,
        }
    )
    # During a candle, the exact time isn't known, so use its close.
    happened = time if at_open else time + MINUTE
    event = Event(
        "exit", reason, happened, minutes.known_at, price, minutes.source,
        {"fill": fill, "r_before_funding": result},
    )
    lines = (
        f"Price: {price_text(price)} (estimated fill {price_text(fill)})",
        f"Result: {r_text(result)} after estimated fees and slippage, before funding",
    )
    return Step(Status.CLOSED, closed, [Update(event, TITLES[reason], lines)])


@dataclass(frozen=True)
class Settlement:
    time: datetime  # rounded to the minute
    rate: float
    price: float


def funding_period(state: State) -> tuple[datetime, datetime]:
    """The first and last settlement times that could count."""
    assert state.entry_time is not None and state.exit_time is not None
    return state.entry_time, state.exit_time


def with_funding(plan: Plan, state: State, settlements: Sequence[Settlement]) -> State:
    """Add funding to the result.

    At the exact entry or exit time, nobody can tell which came first. So a
    cost is charged, but a payment is never added.
    """
    assert state.risk is not None and state.r_before_funding is not None
    start, end = funding_period(state)
    total = 0.0
    for item in settlements:
        if not start <= item.time <= end:
            continue
        amount = -plan.direction * item.rate * item.price
        if item.time == start or (state.exit_at_open and item.time == end):
            amount = min(amount, 0.0)
        total += amount
    funding = total / state.risk
    return state.model_copy(
        update={"funding_r": funding, "net_r": state.r_before_funding + funding}
    )
