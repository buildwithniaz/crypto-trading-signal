"""Results of single-coin test signals sent since launch.

Never use these to choose or change a strategy. Once seen, these dates are no
longer unseen data for later research.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from signalbot.bot import single
from signalbot.bot.model import Status, StoredSignal
from signalbot.bot.single import State
from signalbot.bot.templates import r_text
from signalbot.research.promotion import MIN_TRADES


@dataclass(frozen=True)
class Results:
    trades: int
    wins: int
    average_r: float | None
    profit_factor: float | None  # None without both a win and a loss


def results(values: Sequence[float]) -> Results:
    gains = sum(value for value in values if value > 0)
    losses = -sum(value for value in values if value < 0)
    return Results(
        trades=len(values),
        wins=sum(value > 0 for value in values),
        average_r=sum(values) / len(values) if values else None,
        profit_factor=gains / losses if gains > 0 and losses > 0 else None,
    )


def stats_text(signals: Iterable[StoredSignal]) -> str:
    """Only includes signals sent as tests. Every unknown result is counted."""
    tests = [
        stored
        for stored in signals
        if stored.signal.labelled and stored.signal.setup.kind == single.KIND
    ]
    counts = Counter(stored.status for stored in tests)
    values: dict[str, list[float]] = {}
    pending = 0
    for stored in tests:
        if stored.status != Status.CLOSED:
            continue
        net = State.model_validate(stored.state).net_r
        if net is None:
            pending += 1
        else:
            values.setdefault(stored.signal.setup.strategy, []).append(net)
    everything = [value for group in values.values() for value in group]

    lines = [
        "Observed signal results (no real trades or money)",
        _line("All", results(everything)),
        *(_line(name, results(values[name])) for name in sorted(values)),
        f"Open: {counts[Status.OPEN]} · Waiting: {counts[Status.WAITING]}",
        f"Awaiting funding: {pending} (not in the averages)",
        f"Unresolved: {counts[Status.UNRESOLVED]} (not in the averages)",
        f"Cancelled: {counts[Status.CANCELLED]} · Not sent: {counts[Status.NOT_SENT]} · "
        f"Left out: {counts[Status.SKIPPED]}",
    ]
    if len(everything) < MIN_TRADES:
        lines.append(
            f"⚠️ {len(everything)} results is too few to judge "
            f"(at least {MIN_TRADES} are needed). Luck could explain them."
        )
    lines += [
        "Includes estimated fees and slippage, plus actual funding rates.",
        "Don't use these to choose or change a strategy.",
        "Not financial advice.",
    ]
    return "\n".join(lines)


def _line(name: str, found: Results) -> str:
    if found.average_r is None:
        return f"{name}: no results yet"
    factor = "n/a" if found.profit_factor is None else f"{found.profit_factor:.2f}"
    return (
        f"{name}: {found.trades} closed · average {r_text(found.average_r)} · "
        f"profit factor {factor} · {found.wins} won"
    )
