"""Hand-made 15m price paths for setup tests."""

import pandas as pd
from lookahead import START

from signalbot.features.timeframes import combine_bars
from signalbot.regime.classifier import Regime
from signalbot.setups.base import CONTEXT, LONG, SetupInput

Bar = tuple[float, float, float, float]  # open, high, low, close
MIRROR = 200.0  # a price p becomes 200 - p, so 100 stays the same


def hour(open_: float, high: float, low: float, close: float) -> list[Bar]:
    """Four 15m bars that combine into this 1h bar."""
    return [
        (open_, max(open_, high), open_, open_),
        (open_, high, open_, open_) if high > open_ else (open_, open_, open_, open_),
        (open_, open_, low, open_),
        (open_, max(open_, close), min(open_, close), close),
    ]


def setup_input(
    path: list[Bar],
    direction: int = LONG,
    *,
    regime: Regime | None = None,
    longs_blocked: bool = False,
    volume: list[float] | None = None,
    **hourly: float,
) -> SetupInput:
    """Build tables from a long path. For shorts, the whole path is mirrored.

    `hourly` sets 1h columns, such as ema20=100 and atr14=1.
    """
    if direction != LONG:
        path = [
            (MIRROR - open_, MIRROR - low, MIRROR - high, MIRROR - close)
            for open_, high, low, close in path
        ]
    index = pd.date_range(START + pd.Timedelta("15min"), periods=len(path), freq="15min")
    bars = pd.DataFrame(path, columns=["open", "high", "low", "close"], index=index)
    bars["volume"] = volume if volume is not None else 1.0
    end = index[-1]
    tables = {"15m": bars}
    for name in ("30m", "1h"):
        tables[name] = combine_bars(bars, "15m", name, end)
    for name, value in hourly.items():
        tables["1h"][name] = value if direction == LONG or name == "atr14" else MIRROR - value
    for name in CONTEXT:
        bars[name] = 0.0
    default = Regime.TREND_UP if direction == LONG else Regime.TREND_DOWN
    regimes = pd.DataFrame(
        {
            "regime": int(default if regime is None else regime),
            "btc_regime": int(Regime.RANGE),
            "longs_blocked": longs_blocked,
        },
        index=index,
    )
    return SetupInput(tables, regimes)


def mirrored(price: float, direction: int) -> float:
    return price if direction == LONG else MIRROR - price
