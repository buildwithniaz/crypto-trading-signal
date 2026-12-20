"""Results of observed single-coin signals, sent since launch.

Each strategy is shown in four groups: all, Claude-confirmed, Claude-vetoed and no
review, as in docs/live-observation-plan.md. Never use these to choose or change
a strategy. Once seen, these dates are no longer unseen data for later research.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from signalbot.bot import single
from signalbot.bot.model import Status, StoredSignal
from signalbot.bot.single import State
from signalbot.bot.templates import r_text

# Fixed in docs/live-observation-plan.md: fewer than this is too few to judge.
MIN_TRADES = 50
RISK_PER_TRADE = 0.005  # for T6's portfolio record
PORTFOLIOS = frozenset({"T6"})


@dataclass(frozen=True)
class Results:
    trades: int
    wins: int
    average_r: float | None
    profit_factor: float | None  # None without both a win and a loss
    drawdown_r: float | None = None  # the largest fall in the running total of R


def results(values: Sequence[float]) -> Results:
    """`values` must be in the order the trades closed."""
    gains = sum(value for value in values if value > 0)
    losses = -sum(value for value in values if value < 0)
    total = peak = drawdown = 0.0
    for value in values:
        total += value
        peak = max(peak, total)
        drawdown = max(drawdown, peak - total)
    return Results(
        trades=len(values),
        wins=sum(value > 0 for value in values),
        average_r=sum(values) / len(values) if values else None,
        profit_factor=gains / losses if gains > 0 and losses > 0 else None,
        drawdown_r=drawdown if values else None,
    )


@dataclass(frozen=True)
class Closed:
    strategy: str
    group: str  # "confirmed", "vetoed" or "no review"
    exit_time: datetime
    net_r: float
    portfolio_share: float  # of the record's equity at risk, for T6


def portfolio_drawdown(trades: Sequence[Closed]) -> float | None:
    """T6's record: each trade risks 0.5%, capped at its weight. In closing order."""
    if not trades:
        return None
    equity = peak = 1.0
    drawdown = 0.0
    for trade in trades:
        equity *= 1 + trade.net_r * trade.portfolio_share
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
    return drawdown


def closed_trades(
    signals: Iterable[StoredSignal], reviews: Mapping[str, str | None]
) -> tuple[list[Closed], Counter[str]]:
    """Closed trades with their final result, in closing order, and other counts."""
    found, counts = [], Counter[str]()
    for stored in signals:
        signal = stored.signal
        if not signal.labelled or signal.setup.kind != single.KIND:
            continue
        counts[stored.status] += 1
        if stored.status != Status.CLOSED:
            continue
        state = State.model_validate(stored.state)
        if state.net_r is None or state.exit_time is None:
            counts["awaiting funding"] += 1
            continue
        decision = reviews.get(signal.id)
        group = {"CONFIRM": "confirmed", "VETO": "vetoed"}.get(decision or "", "no review")
        weight = signal.plan.get("weight")
        share = RISK_PER_TRADE
        if weight is not None and state.risk and state.entry_fill:
            # Risking 0.5% would need a position this large, so cap it at the weight.
            share = min(RISK_PER_TRADE, float(weight) * state.risk / state.entry_fill)
        found.append(Closed(signal.setup.strategy, group, state.exit_time, state.net_r, share))
    found.sort(key=lambda trade: trade.exit_time)
    return found, counts


def stats_text(
    signals: Iterable[StoredSignal],
    reviews: Mapping[str, str | None] | None = None,
    scans: Mapping[str, int] | None = None,
) -> str:
    """Only signals sent with the label. Every unknown result is counted."""
    trades, counts = closed_trades(signals, reviews or {})
    lines = ["Observed signal results (no real trades or money)"]
    names = sorted({trade.strategy for trade in trades})
    if not names:
        lines.append("No closed signals yet.")
    for name in names:
        mine = [trade for trade in trades if trade.strategy == name]
        lines.append(f"{name}:")
        for group in ("all", "confirmed", "vetoed", "no review"):
            chosen = [t for t in mine if group == "all" or t.group == group]
            lines.append(_line(f"  {group}", results([t.net_r for t in chosen])))
        if name in PORTFOLIOS:
            drawdown = portfolio_drawdown(mine)
            if drawdown is not None:
                lines.append(f"  portfolio record max drawdown: {drawdown:.1%}")
        if len(mine) < MIN_TRADES:
            lines.append(
                f"  ⚠️ {len(mine)} closed is too few to judge (at least {MIN_TRADES} are "
                "needed). Luck could explain these."
            )
    lines += [
        f"Open: {counts[Status.OPEN]} · Waiting: {counts[Status.WAITING]}",
        f"Awaiting funding: {counts['awaiting funding']} (not in the averages)",
        f"Unresolved: {counts[Status.UNRESOLVED]} (not in the averages)",
        f"Cancelled: {counts[Status.CANCELLED]} · Not sent: {counts[Status.NOT_SENT]} · "
        f"Left out: {counts[Status.SKIPPED]}",
    ]
    if scans:
        lines.append(
            "4h closes: "
            + ", ".join(f"{count} {status}" for status, count in sorted(scans.items()))
        )
    lines += [
        "Includes estimated fees and slippage, plus actual funding rates.",
        "Don't use these to choose or change a strategy.",
        "Not financial advice.",
    ]
    return "\n".join(lines)


def _line(name: str, found: Results) -> str:
    if found.average_r is None:
        return f"{name}: none"
    factor = "n/a" if found.profit_factor is None else f"{found.profit_factor:.2f}"
    return (
        f"{name}: {found.trades} closed · average {r_text(found.average_r)} · "
        f"profit factor {factor} · {found.wins} won · max drawdown {found.drawdown_r:.1f}R"
    )
