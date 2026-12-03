"""Round 2's relative strength portfolios (H2a and H2b). No stops, no look-ahead.

The rules are in docs/phase-2-round-2-plan.md.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

SLOTS = 3  # in each direction


@dataclass(frozen=True)
class RotationVariant:
    """One fixed choice of rules. Every variant counts as a trial."""

    name: str
    days: int  # how far back returns are measured: 7 or 30
    top: int  # the watchlist ranks it can hold, such as 10 for ranks 1-10


@dataclass(frozen=True)
class RotationStrategy:
    name: str
    long_short: bool
    variants: tuple[RotationVariant, ...]  # in a fixed order, which also breaks ties


@dataclass(frozen=True)
class Candidate:
    """A coin that passed every rule except the ones about its score."""

    symbol: str
    score: float
    rank: int  # on the watchlist. The lower one wins a tie.


def relative_strength(coin_return: float, btc_return: float) -> float:
    """The coin's growth divided by BTC's, minus 1. NaN if either is missing."""
    growth = 1 + btc_return
    return (1 + coin_return) / growth - 1 if growth > 0 else np.nan


def choose_weights(candidates: Sequence[Candidate], *, long_short: bool) -> dict[str, float]:
    """Each chosen coin's share of equity. Negative means short.

    Only coins that beat BTC are bought, and only coins that lag it are shorted.
    """
    strongest = sorted(
        (c for c in candidates if c.score > 0), key=lambda c: (-c.score, c.rank)
    )
    if not long_short:
        return {c.symbol: 1 / SLOTS for c in strongest[:SLOTS]}
    weakest = sorted((c for c in candidates if c.score < 0), key=lambda c: (c.score, c.rank))
    count = min(SLOTS, len(strongest), len(weakest))
    size = 1 / (2 * SLOTS)
    return {c.symbol: size for c in strongest[:count]} | {
        c.symbol: -size for c in weakest[:count]
    }


def _variants() -> tuple[RotationVariant, ...]:
    return tuple(
        RotationVariant(f"{days}d-top{top}", days, top) for days in (7, 30) for top in (10, 20)
    )


ROTATIONS: dict[str, RotationStrategy] = {
    "H2a": RotationStrategy("H2a", False, _variants()),
    "H2b": RotationStrategy("H2b", True, _variants()),
}
