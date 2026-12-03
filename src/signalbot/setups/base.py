"""What every setup shares. The scanner and backtester both use `find_signals`."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signalbot.regime.classifier import Regime

LONG, SHORT = 1, -1
MIN_STOP_ATR = 0.5
MAX_STOP_ATR = 2.5
# For strategies that plan a set stop distance.
STOP_TOLERANCE_ATR = 0.5

# Features saved with each signal, for the funding and OI comparison.
CONTEXT = ("funding_8h", "funding_above", "funding_below", "oi_change_4h", "oi_status")
SIGNAL_COLUMNS = ("direction", "price", "stop", "atr", "regime", "btc_regime", *CONTEXT)


@dataclass(frozen=True)
class Variant:
    """One fixed choice of rules. Every variant counts as a trial."""

    name: str
    rule: str
    target_r: float  # before costs


@dataclass(frozen=True)
class SetupInput:
    """One coin's features, by timeframe, and its regime at each 15m time."""

    tables: Mapping[str, pd.DataFrame]
    regime: pd.DataFrame


@dataclass(frozen=True)
class Side:
    """One direction's prices. Shorts are flipped, so each rule is written once.

    When flipped, every price is negative, and highs and lows swap. "Above" and
    "higher" then mean further in the trade's direction, long or short.
    """

    direction: int
    tables: Mapping[str, pd.DataFrame]
    allowed: np.ndarray  # whether the regime allows a trade, at each 15m time

    @property
    def times(self) -> pd.DatetimeIndex:
        return self.tables["15m"].index

    def price(self, timeframe: str, name: str) -> np.ndarray:
        """A price column, flipped for shorts. Use the long name: "low" or "swing_low"."""
        if self.direction == SHORT:
            swap = {"high": "low", "low": "high"}
            name = "_".join(swap.get(part, part) for part in name.split("_"))
        return self.direction * self.tables[timeframe][name].to_numpy(float)

    def plain(self, timeframe: str, name: str) -> np.ndarray:
        """A column that isn't a price, such as ATR or relative volume."""
        return self.tables[timeframe][name].to_numpy(float)


# Returns the row of each signal in the 15m table, then its flipped stop and its ATR.
Found = list[tuple[int, float, float]]
Finder = Callable[[Side, str], Found]


@dataclass(frozen=True)
class Strategy:
    """A setup on one timeframe. Each strategy is judged separately."""

    name: str
    timeframe: str
    time_stop: pd.Timedelta
    long_regimes: frozenset[Regime]
    short_regimes: frozenset[Regime]
    variants: tuple[Variant, ...]  # in a fixed order, which also breaks ties
    find: Finder

    def __post_init__(self) -> None:
        if min(variant.target_r for variant in self.variants) < 1.5:
            raise ValueError("targets must be at least 1.5R")
        if (self.long_regimes | self.short_regimes) & {Regime.UNKNOWN, Regime.CHAOS}:
            raise ValueError("trades are never allowed in unknown or chaos")


def stop_is_valid(price: float, stop: float, atr: float, direction: int = LONG) -> bool:
    """The stop must be on the losing side, 0.5 to 2.5 ATR away. NaN is never valid."""
    distance = direction * (price - stop)
    return bool(atr > 0 and MIN_STOP_ATR * atr <= distance <= MAX_STOP_ATR * atr)


def planned_stop_is_valid(
    price: float, stop: float, atr: float, planned_atr: float, direction: int = LONG
) -> bool:
    """The stop must be within 0.5 ATR of its planned distance. NaN is never valid."""
    distance = direction * (price - stop)
    low, high = planned_atr - STOP_TOLERANCE_ATR, planned_atr + STOP_TOLERANCE_ATR
    return bool(atr > 0 and distance > 0 and low * atr <= distance <= high * atr)


def find_signals(strategy: Strategy, variant: Variant, data: SetupInput) -> pd.DataFrame:
    """All signals, indexed by when they became known. Each uses only data from then.

    If a long and a short signal appear together, neither is used.
    """
    table = data.tables["15m"]
    regime = data.regime.reindex(table.index)
    rows: dict[int, list[dict[str, float]]] = {}
    for direction, regimes in (
        (LONG, strategy.long_regimes),
        (SHORT, strategy.short_regimes),
    ):
        allowed = regime["regime"].isin([int(item) for item in regimes]).to_numpy()
        if direction == LONG:
            # A missing value counts as blocked.
            allowed = allowed & regime["longs_blocked"].eq(False).to_numpy()
        for row, stop, atr in strategy.find(Side(direction, data.tables, allowed), variant.rule):
            rows.setdefault(row, []).append(
                {
                    "direction": direction,
                    "price": float(table["close"].iloc[row]),
                    "stop": direction * stop,
                    "atr": atr,
                }
            )
    kept = sorted(row for row, found in rows.items() if len(found) == 1)
    times = table.index[kept]
    signals = pd.DataFrame(
        [rows[row][0] for row in kept], columns=["direction", "price", "stop", "atr"], index=times
    )
    signals = signals.join(regime.loc[times, ["regime", "btc_regime"]])
    signals = signals.join(table.loc[times, list(CONTEXT)])
    return signals.astype(float)[list(SIGNAL_COLUMNS)]
