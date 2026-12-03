"""Turns scan results into single-coin signals, and sends them.

Signals are limited like the backtest's trades, because many altcoin longs are
really one bet on BTC. Any signal that's left out is saved with the reason.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from signalbot.backtest.costs import slippage
from signalbot.bot import single
from signalbot.bot.labels import LabelGate
from signalbot.bot.model import DataPoint, Signal, Status
from signalbot.bot.promotion import Setup
from signalbot.bot.review import Reviewer
from signalbot.bot.sender import Sender
from signalbot.bot.single import Plan
from signalbot.bot.store import Store
from signalbot.bot.templates import signal_message
from signalbot.bot.tracker import Tracker
from signalbot.config import AppConfig, BacktestConfig
from signalbot.regime.classifier import Regime
from signalbot.scanner.live_strategies import TREND_STRATEGIES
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
        regime=Regime(candidate.regime).name,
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
        """Returns how many signals were queued."""
        for symbol, why in result.skipped.items():
            log.info("not scanned: %s: %s", symbol, why)
        # As in the backtest, the highest past volume goes first.
        ordered = sorted(
            result.candidates, key=lambda c: (-(c.past_volume or 0.0), c.symbol)
        )
        queued = 0
        for candidate in ordered:
            if candidate.decision_time != result.decision_time:
                raise ValueError("a candidate has the wrong decision time")
            queued += await self._publish(candidate)
        return queued

    async def _publish(self, candidate: Candidate) -> bool:
        if self._stopped(candidate.decision_time):
            return False
        setup = Setup(candidate.strategy, candidate.variant, single.KIND)
        labelled = self._gate.needs_label(setup)
        window = timedelta(minutes=self._config.telegram.entry_window_minutes)
        plan = make_plan(self._config.backtest, candidate)
        valid = plan if isinstance(plan, Plan) else None
        signal = make_signal(candidate, valid, window, labelled)
        if valid is None:
            return self._skip(signal, str(plan))
        limited = RULES.get(candidate.strategy, PlanRules()).limited
        if limited and (
            why := self._over_limit(signal.setup.strategy, signal.subject, valid.direction)
        ):
            return self._skip(signal, why)

        try:
            review = await self._reviewer.review(signal)
        except Exception as error:
            return self._skip(signal, f"the review failed: {type(error).__name__}")
        if review.rejected:
            return self._skip(signal, f"rejected by the review: {review.note or 'no reason'}")
        if review.note:
            # One line, so a note can't look like another part of the message.
            note = " ".join(review.note.split())[:MAX_NOTE]
            signal = replace(signal, evidence=(*signal.evidence, f"review: {note}"))

        # The review could have taken a while.
        if self._stopped(signal.decision_time):
            return False
        message = signal_message(signal, single.headline(signal, valid), single.levels(valid))
        now = self._now()
        if not self._store.add_signal(signal, Status.QUEUED, now, message=message):
            return False
        await self._sender.deliver(message.key)
        self._tracker.reconcile()
        return True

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

    def _over_limit(self, strategy: str, symbol: str, direction: int) -> str | None:
        """Each strategy has its own limits. Waiting signals count too."""
        limits = self._config.backtest
        active = [
            item
            for item in self._store.active()
            if item.signal.setup.kind == single.KIND
            and item.signal.setup.strategy == strategy
        ]
        if any(item.signal.subject == symbol for item in active):
            return "there's already an active signal for this coin"
        if len(active) >= limits.max_positions:
            return "too many active signals"
        same = sum(Plan.model_validate(i.signal.plan).direction == direction for i in active)
        if same >= limits.max_same_direction:
            return "too many active signals in this direction"
        if (len(active) + 1) * limits.risk_per_trade > limits.max_open_risk * (1 + 1e-9):
            return "too much open risk"
        return None

    def _skip(self, signal: Signal, reason: str) -> bool:
        log.info("%s left out: %s", signal.id, reason)
        self._store.add_signal(signal, Status.SKIPPED, self._now(), reason=reason)
        return False
