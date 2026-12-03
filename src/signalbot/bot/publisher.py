"""Turns scan results into single-coin signals, and sends them.

Signals are limited like the backtest's trades, because many altcoin longs are
really one bet on BTC. Any signal that's left out is saved with the reason.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from signalbot.backtest.costs import slippage
from signalbot.bot import single
from signalbot.bot.labels import LabelGate
from signalbot.bot.labels import LABEL
from signalbot.bot.model import DISCLAIMER, DataPoint, Message, MessageStatus, Signal, Status
from signalbot.bot.promotion import Setup
from signalbot.bot.review import Review, Reviewer
from signalbot.bot.sender import Sender
from signalbot.bot.single import Plan, State
from signalbot.bot.store import Store
from signalbot.bot.templates import price_text, signal_message, time_text
from signalbot.bot.tracker import Tracker
from signalbot.config import AppConfig, BacktestConfig
from signalbot.regime.classifier import Regime
from signalbot.scanner.live_strategies import TREND_STRATEGIES
from signalbot.scanner import t6
from signalbot.scanner.t6 import SIX_HOURS, STOP_ATR
from signalbot.scanner.scan import Candidate, ScanResult
from signalbot.setups.base import MAX_STOP_ATR, MIN_STOP_ATR, STOP_TOLERANCE_ATR

log = logging.getLogger(__name__)

MAX_NOTE = 300

# From docs/phase-2-development-report.md. These are only shown in messages, and
# have no effect on the label.
DEVELOPMENT_RESULTS = {
    "A-1h": "REJECTED (no trades)",
    "B-30m": "REJECTED (-0.295R)",
    "B-1h": "REJECTED (-0.096R)",
    "C-30m": "REJECTED (no trades)",
    "C-1h": "REJECTED (no trades)",
    "H3": "REJECTED (-0.022R)",
    "H3-fast": "NOT TESTED",
    "T6": "NOT TESTED",
}
DESCRIPTIONS = {
    "A": "Pullback in a trend",
    "B": "Breakout from a range",
    "C": "Sweep of a swing level",
    "H3": "4h channel breakout",
    "T6": "6h trend",
}


@dataclass(frozen=True)
class PlanRules:
    """How a strategy's stop works, and whether the backtest's limits apply."""

    min_stop_atr: float = MIN_STOP_ATR
    max_stop_atr: float = MAX_STOP_ATR
    trail_atr: float | None = None
    trail_every: timedelta | None = None
    trail_from_signal: bool = True
    stop_from_entry_atr: float | None = None
    # T6 limits itself with its picks, so the backtest's limits don't apply.
    limited: bool = True


def _trend_rules() -> dict[str, PlanRules]:
    """H3's stop must be within 0.5 ATR of its planned distance, as in round 2."""
    return {
        name: PlanRules(
            min_stop_atr=item.stop_atr - STOP_TOLERANCE_ATR,
            max_stop_atr=item.stop_atr + STOP_TOLERANCE_ATR,
            trail_atr=item.stop_atr,
            trail_every=item.trail_every,
        )
        for name, item in TREND_STRATEGIES.items()
    }


RULES: dict[str, PlanRules] = {
    **_trend_rules(),
    # T6's stop is 2.5 ATR from the actual entry price, and must be 2.0-3.0 ATR away.
    "T6": PlanRules(
        min_stop_atr=STOP_ATR - STOP_TOLERANCE_ATR,
        max_stop_atr=STOP_ATR + STOP_TOLERANCE_ATR,
        trail_atr=STOP_ATR,
        trail_every=SIX_HOURS.to_pytimedelta(),
        trail_from_signal=False,
        stop_from_entry_atr=STOP_ATR,
        limited=False,
    ),
}


def order_value(config: BacktestConfig, candidate: Candidate, volume: float) -> float:
    """The backtest's order size, using its starting equity. Only for estimating costs."""
    equity = config.starting_equity
    largest = min(equity * config.max_position_equity, volume * config.max_volume_share)
    distance = abs(candidate.price - candidate.stop)
    if distance <= 0:
        return 0.0
    return min(equity * config.risk_per_trade / distance * candidate.price, largest)


def make_plan(config: BacktestConfig, candidate: Candidate) -> Plan | str:
    """The plan, or why there isn't one."""
    if candidate.past_atr is None or candidate.past_volume is None:
        return "its recent volatility or volume is unknown"
    if candidate.direction not in ("long", "short"):
        return f"unknown direction: {candidate.direction}"
    value = order_value(config, candidate, candidate.past_volume)
    if value < config.min_order_value:
        return "its order would be too small"
    rules = RULES.get(candidate.strategy, PlanRules())
    plan = Plan(
        direction=1 if candidate.direction == "long" else -1,
        price=candidate.price,
        stop=candidate.stop,
        target_r=candidate.target_r,
        time_limit=candidate.time_limit,
        atr=candidate.atr,
        min_stop_atr=rules.min_stop_atr,
        max_stop_atr=rules.max_stop_atr,
        trail_atr=rules.trail_atr,
        trail_every=rules.trail_every,
        trail_from_signal=rules.trail_from_signal,
        stop_from_entry_atr=rules.stop_from_entry_atr,
        weight=candidate.weight,
        max_cost_r=config.max_cost_r,
        expected_slippage=slippage(
            config, candidate.past_atr, candidate.past_volume, value
        ),
        slippage_multiplier=config.slippage_multiplier,
        taker_fee=config.taker_fee,
        target_fee=config.maker_fee if config.targets_use_maker else config.taker_fee,
        target_has_slippage=not config.targets_use_maker,
    )
    return plan.entry_problem(candidate.price) or plan


def make_signal(
    candidate: Candidate, plan: Plan | None, window: timedelta, labelled: bool
) -> Signal:
    coin = single.coin_name(candidate.symbol)
    prefix = "T" if labelled else "S"
    time = candidate.decision_time
    stop_atr = abs(candidate.price - candidate.stop) / candidate.atr
    description = DESCRIPTIONS.get(candidate.strategy.split("-")[0], candidate.strategy)
    rule = candidate.variant.rsplit("-", 1)[0]
    data = [
        DataPoint("candles", candidate.candles_until, candidate.candles_source),
        DataPoint("funding", candidate.funding_until, candidate.funding_source),
    ]
    if candidate.oi_until and candidate.oi_source:
        data.append(DataPoint("OI", candidate.oi_until, candidate.oi_source))
    return Signal(
        id=f"{prefix}-{time:%Y%m%d-%H%M}-{coin}-{candidate.strategy.replace('-', '').upper()}",
        setup=Setup(candidate.strategy, candidate.variant, single.KIND),
        timeframe=candidate.timeframe,
        subject=candidate.symbol,
        decision_time=time,
        valid_until=time + window,
        labelled=labelled,
        regime="not used" if candidate.strategy == t6.NAME else Regime(candidate.regime).name,
        result=DEVELOPMENT_RESULTS.get(candidate.strategy, "no result on record"),
        evidence=(
            f"{description} ({rule})",
            f"the stop is {stop_atr:.1f} ATR away",
            f"OI {candidate.oi_status}",
        ),
        data=tuple(data),
        plan=plan.model_dump(mode="json") if plan else {},
    )


class Publisher:
    def __init__(
        self,
        store: Store,
        sender: Sender,
        gate: LabelGate,
        tracker: Tracker,
        reviewer: Reviewer,
        config: AppConfig,
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._sender = sender
        self._gate = gate
        self._tracker = tracker
        self._reviewer = reviewer
        self._config = config
        self._now = now

    async def publish(self, result: ScanResult) -> int:
        """Returns how many signals were queued.

        Every new signal is reviewed first, in priority order: H3, H3-fast, then T6.
        """
        for symbol, why in result.skipped.items():
            log.info("not scanned: %s: %s", symbol, why)
        if any(c.decision_time != result.decision_time for c in result.candidates):
            raise ValueError("a candidate has the wrong decision time")
        if self._stopped(result.decision_time):
            return 0
        trends = self._prepare_trends(result.candidates)
        rebalance = None
        if t6.NAME in self._config.telegram.strategies and t6.is_rebalance(result.decision_time):
            if "all" in result.skipped:
                log.warning("no T6 rebalance: %s", result.skipped["all"])
            else:
                picks = [c for c in result.candidates if c.strategy == t6.NAME]
                rebalance = self._prepare_rebalance(result.decision_time, picks)
        new = [signal for signal, _ in trends]
        if rebalance:
            new += [signal for signal, _, _ in rebalance.entries]
        reviews = await self._review(new)
        # The reviews could have taken a while.
        if self._stopped(result.decision_time):
            return 0
        queued = 0
        for signal, plan in trends:
            queued += await self._send(signal, plan, reviews[signal.id])
        if rebalance:
            queued += await self._send_rebalance(rebalance, reviews)
        return queued

    def _prepare_trends(self, candidates: list[Candidate]) -> list[tuple[Signal, Plan]]:
        """Signals that pass every rule. Any that don't are saved with the reason."""
        # H3 first, then H3-fast. As in the backtest, the highest past volume goes first.
        order = {name: number for number, name in enumerate(TREND_STRATEGIES)}
        ordered = sorted(
            (c for c in candidates if c.strategy != t6.NAME),
            key=lambda c: (order.get(c.strategy, len(order)), -(c.past_volume or 0.0), c.symbol),
        )
        window = timedelta(minutes=self._config.telegram.entry_window_minutes)
        ready: list[tuple[Signal, Plan]] = []
        for candidate in ordered:
            setup = Setup(candidate.strategy, candidate.variant, single.KIND)
            plan = make_plan(self._config.backtest, candidate)
            valid = plan if isinstance(plan, Plan) else None
            signal = make_signal(candidate, valid, window, self._gate.needs_label(setup))
            if valid is None:
                self._skip(signal, str(plan))
                continue
            limited = RULES.get(candidate.strategy, PlanRules()).limited
            pending = [(s.setup.strategy, s.subject, p.direction) for s, p in ready]
            why = limited and self._over_limit(
                signal.setup.strategy, signal.subject, valid.direction, pending
            )
            if why:
                self._skip(signal, why)
                continue
            ready.append((signal, valid))
        return ready

    async def _review(self, signals: list[Signal]) -> dict[str, Review]:
        """Never raises. A failure means no review, and the signal is still sent."""
        now = self._now()
        if not signals:
            return {}
        try:
            used = self._store.reviews_used(now.replace(hour=0, minute=0, second=0, microsecond=0))
            found = await self._reviewer.review_all(signals, used)
        except Exception as error:
            log.error("reviews failed: %s", type(error).__name__)
            found = {}
        missing = Review(
            "no review", now, self._now(), "", details={"why": "the review failed"}
        )
        return {signal.id: found.get(signal.id, missing) for signal in signals}

    async def _send(self, signal: Signal, plan: Plan, review: Review) -> bool:
        # A veto only marks the signal. It's sent either way.
        signal = replace(signal, evidence=(*signal.evidence, review.line()))
        message = signal_message(signal, single.headline(signal, plan), single.levels(plan))
        if not self._store.add_signal(
            signal, Status.QUEUED, self._now(), message=message, review=review
        ):
            return False
        await self._sender.deliver(message.key)
        self._tracker.reconcile()
        return True

    def _prepare_rebalance(
        self, decision_time: datetime, picks: list[Candidate]
    ) -> "Rebalance | None":
        """T6's weekly message: new positions, continuing ones and ones that close.

        A coin that isn't picked again closes at the first full minute after the
        message. One that's picked again in the same direction continues.
        """
        key = f"rebalance:{t6.NAME}:{decision_time:%Y%m%d-%H%M}"
        if self._store.message(key):
            return None
        window = timedelta(minutes=self._config.telegram.entry_window_minutes)
        held = {
            item.signal.subject: item
            for item in self._store.active()
            if item.signal.setup.strategy == t6.NAME
        }
        picked = {c.symbol: c for c in picks}
        continuing, leaving = [], []
        for symbol, item in held.items():
            direction = Plan.model_validate(item.signal.plan).direction
            pick = picked.get(symbol)
            same = pick is not None and (pick.direction == "long") == (direction > 0)
            (continuing if same else leaving).append(item)
        labelled = self._gate.needs_label(Setup(t6.NAME, t6.VARIANT, single.KIND))
        found = Rebalance(key, decision_time, window, labelled, continuing, leaving)
        for candidate in sorted(picks, key=lambda c: (c.direction != "long", c.rank or 0)):
            if candidate.symbol in held:
                if held[candidate.symbol] in leaving:
                    signal = replace(
                        make_signal(candidate, None, window, labelled), message_key=key
                    )
                    found.left_out.append((signal, "its previous position is still closing"))
                continue
            plan = make_plan(self._config.backtest, candidate)
            valid = plan if isinstance(plan, Plan) else None
            signal = replace(make_signal(candidate, valid, window, labelled), message_key=key)
            if valid is None:
                found.left_out.append((signal, str(plan)))
            else:
                found.entries.append((signal, valid, candidate))
        return found

    async def _send_rebalance(self, found: "Rebalance", reviews: dict[str, Review]) -> int:
        now = self._now()
        for signal, reason in found.left_out:
            self._skip(signal, reason)
        added = []
        for signal, plan, candidate in found.entries:
            review = reviews[signal.id]
            signal = replace(signal, evidence=(*signal.evidence, review.line()))
            if self._store.add_signal(signal, Status.QUEUED, now, review=review):
                added.append((signal, plan, candidate))
        text = rebalance_text(
            found.decision_time,
            found.decision_time + found.window,
            added,
            found.continuing,
            found.leaving,
            found.left_out,
            found.labelled,
        )
        expires = found.decision_time + found.window
        self._store.queue(Message(found.key, "rebalance", text, expires_at=expires), now)
        await self._sender.deliver(found.key)
        sent = self._store.message(found.key)
        at = sent.finished_at if sent and sent.status == MessageStatus.SENT else None
        for item in found.leaving:
            state = State.model_validate(item.state) if item.state else None
            if state is None or state.exit_requested_at is not None:
                continue
            asked = state.model_copy(update={"exit_requested_at": at or self._now()})
            self._store.change_signal(
                item.signal.id, item.status, item.status,
                asked.model_dump(mode="json"), self._now(),
            )
        self._tracker.reconcile()
        return len(added)

    def _stopped(self, decision_time: datetime) -> bool:
        """Signals missed while paused are never sent, even after /resume."""
        resumed = self._store.setting("resumed_at")
        missed = resumed is not None and decision_time <= datetime.fromisoformat(resumed)
        window = timedelta(minutes=self._config.telegram.entry_window_minutes)
        too_late = self._now() >= decision_time + window
        return (
            not self._config.telegram.scanning_enabled
            or self._store.paused
            or missed
            or too_late
        )

    def _over_limit(
        self,
        strategy: str,
        symbol: str,
        direction: int,
        pending: list[tuple[str, str, int]] = (),  # type: ignore[assignment]
    ) -> str | None:
        """Each strategy has its own limits. Waiting and pending signals count too."""
        limits = self._config.backtest
        active = [
            (item.signal.subject, Plan.model_validate(item.signal.plan).direction)
            for item in self._store.active()
            if item.signal.setup.kind == single.KIND and item.signal.setup.strategy == strategy
        ]
        active += [(coin, side) for name, coin, side in pending if name == strategy]
        if any(coin == symbol for coin, _ in active):
            return "there's already an active signal for this coin"
        if len(active) >= limits.max_positions:
            return "too many active signals"
        if sum(side == direction for _, side in active) >= limits.max_same_direction:
            return "too many active signals in this direction"
        if (len(active) + 1) * limits.risk_per_trade > limits.max_open_risk * (1 + 1e-9):
            return "too much open risk"
        return None

    def _skip(self, signal: Signal, reason: str) -> bool:
        log.info("%s left out: %s", signal.id, reason)
        self._store.add_signal(signal, Status.SKIPPED, self._now(), reason=reason)
        return False


@dataclass
class Rebalance:
    key: str
    decision_time: datetime
    window: timedelta
    labelled: bool
    continuing: list
    leaving: list
    entries: list[tuple[Signal, Plan, Candidate]] = field(default_factory=list)
    left_out: list[tuple[Signal, str]] = field(default_factory=list)


def _side(plan_or_direction: object) -> str:
    direction = getattr(plan_or_direction, "direction", plan_or_direction)
    return "LONG" if direction in (1, "long") else "SHORT"


def rebalance_text(
    decision_time: datetime,
    entry_until: datetime,
    entries: list[tuple[Signal, Plan, Candidate]],
    continuing: list,
    leaving: list,
    left_out: list[tuple[Signal, str]],
    labelled: bool,
) -> str:
    """One plain message for the whole rebalance."""
    lines = [
        f"{t6.NAME} weekly rebalance · 6h trend portfolio ({t6.VARIANT})",
        "Observation only: no buying or selling, and no real money.",
        f"Development test: {DEVELOPMENT_RESULTS[t6.NAME]}",
        f"Rebalance: {time_text(decision_time)}",
        "",
        f"New positions (entry: first full minute after this message, until "
        f"{time_text(entry_until)}):",
    ]
    for signal, plan, candidate in entries:
        coin = single.coin_name(signal.subject)
        weight = f"{(candidate.weight or 0):.0%}"
        momentum = f"{(candidate.score or 0):+.1%}"
        lines.append(
            f"  {_side(plan)} {coin} · weight {weight} · 30-day momentum {momentum}"
        )
        lines.append(
            f"    about {price_text(plan.price)}, stop about {price_text(plan.stop)} "
            f"(2.5 ATR from entry, trailing at each 6h close) · ID {signal.id}"
        )
        lines.extend(
            f"    {item}" for item in signal.evidence if item.startswith("Claude review")
        )
    if not entries:
        lines.append("  none")
    for title, items in (("Continuing", continuing), ("Closing at the next full minute", leaving)):
        names = [
            f"{_side(Plan.model_validate(i.signal.plan))} "
            f"{single.coin_name(i.signal.subject)} ({i.signal.id})"
            for i in items
        ]
        lines.append(f"{title}: {', '.join(names) or 'none'}")
    if left_out:
        lines.append("Left out by the rules:")
        lines.extend(
            f"  {single.coin_name(signal.subject)}: {reason}" for signal, reason in left_out
        )
    source = entries[0][2].candles_source if entries else "binanceusdm:rest"
    lines += [f"Data: 6h bars to {time_text(decision_time)} ({source})", DISCLAIMER]
    text = "\n".join(lines)
    return f"{LABEL}\n{text}" if labelled else text
