"""Every feature, registered here. Setups and regimes may use only these.

The look-ahead tests run on everything in FEATURES. Another test fails if a
calculation isn't used by a registered feature.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta

import pandas as pd

from signalbot.features.funding import funding_features
from signalbot.features.indicators import (
    atr,
    channel,
    ema,
    macd,
    past_return,
    relative_volume,
    rsi,
    true_range,
)
from signalbot.features.patterns import candlesticks
from signalbot.features.structure import market_structure, swings, zones
from signalbot.features.timeframes import BAR, STEPS, build_bars, latest_known
from signalbot.features.vwap import anchored_vwap, session_vwap
from signalbot.marketdata.funding import FundingHistory, empty_funding
from signalbot.marketdata.oi import STATUS_CODES, OpenInterestHistory

OI_PERIOD = timedelta(hours=4)
ALL = ("15m", "30m", "1h", "4h")
RETURN_DAYS = (7, 30)
CHANNEL_BARS = (60, 120)


@dataclass(frozen=True)
class CoinData:
    """One coin's inputs. Candles are 15m, indexed by open time."""

    symbol: str
    candles: pd.DataFrame
    end: pd.Timestamp
    funding: FundingHistory = field(default_factory=empty_funding)
    open_interest: OpenInterestHistory | None = None


@dataclass(frozen=True)
class Context:
    data: CoinData
    bars: Mapping[str, pd.DataFrame]
    timeframe: str

    @property
    def current(self) -> pd.DataFrame:
        return self.bars[self.timeframe]


Compute = Callable[[Context], pd.DataFrame]


@dataclass(frozen=True)
class Feature:
    name: str
    timeframes: tuple[str, ...]
    compute: Compute


FEATURES: dict[str, Feature] = {}


def feature(name: str, timeframes: tuple[str, ...] = ALL) -> Callable[[Compute], Compute]:
    def register(compute: Compute) -> Compute:
        if name in FEATURES:
            raise ValueError(f"duplicate feature: {name}")
        FEATURES[name] = Feature(name, timeframes, compute)
        return compute

    return register


@feature("trend")
def _trend(context: Context) -> pd.DataFrame:
    close = context.current["close"]
    return pd.DataFrame({f"ema{n}": ema(close, n) for n in (20, 50, 200)})


@feature("momentum")
def _momentum(context: Context) -> pd.DataFrame:
    close = context.current["close"]
    return macd(close).assign(rsi14=rsi(close))


@feature("volatility")
def _volatility(context: Context) -> pd.DataFrame:
    bars = context.current
    return pd.DataFrame({"true_range": true_range(bars), "atr14": atr(bars)})


@feature("volume")
def _volume(context: Context) -> pd.DataFrame:
    return pd.DataFrame({"relative_volume": relative_volume(context.current["volume"])})


@feature("candlesticks")
def _candlesticks(context: Context) -> pd.DataFrame:
    return candlesticks(context.current)


@feature("structure")
def _structure(context: Context) -> pd.DataFrame:
    swing = swings(context.current, STEPS[context.timeframe])
    return pd.concat([swing, market_structure(swing)], axis=1)


@feature("zones")
def _zones(context: Context) -> pd.DataFrame:
    bars = context.current
    return zones(bars, swings(bars, STEPS[context.timeframe]), atr(bars))


@feature("returns", ("15m",))
def _returns(context: Context) -> pd.DataFrame:
    """Bars are on a regular grid, so each step back is exactly 15 minutes."""
    close = context.current["close"]
    return pd.DataFrame(
        {
            f"return_{days}d": past_return(close, pd.Timedelta(days=days) // BAR)
            for days in RETURN_DAYS
        }
    )


@feature("channels", ("4h",))
def _channels(context: Context) -> pd.DataFrame:
    return pd.concat(
        [
            channel(context.current, length)
            .add_prefix("channel_")
            .add_suffix(f"_{length}")
            for length in CHANNEL_BARS
        ],
        axis=1,
    )


@feature("vwap", ("15m",))
def _vwap(context: Context) -> pd.DataFrame:
    """Session VWAP, plus VWAP from the latest confirmed 1h swing low and high."""
    bars = context.current
    hourly = swings(context.bars["1h"], STEPS["1h"])
    anchors = latest_known(hourly, bars.index, "1h")
    return pd.DataFrame(
        {
            "session_vwap": session_vwap(bars),
            "vwap_from_low": anchored_vwap(bars, anchors["swing_low_open"]),
            "vwap_from_high": anchored_vwap(bars, anchors["swing_high_open"]),
        }
    )


@feature("funding", ("15m",))
def _funding(context: Context) -> pd.DataFrame:
    return funding_features(context.data.funding, context.current.index)


@feature("oi", ("15m",))
def _open_interest(context: Context) -> pd.DataFrame:
    times = context.current.index
    history = context.data.open_interest
    if history is None:
        unavailable = float(STATUS_CODES["unavailable"])
        return pd.DataFrame({"oi_change_4h": float("nan"), "oi_status": unavailable}, index=times)
    change, status = history.changes(context.data.symbol, times, OI_PERIOD)
    return pd.DataFrame({"oi_change_4h": change, "oi_status": status.astype(float)}, index=times)


def compute_features(
    data: CoinData, features: Mapping[str, Feature] = FEATURES
) -> dict[str, pd.DataFrame]:
    """Bars and features for each timeframe, indexed by when they became known."""
    bars = build_bars(data.candles, data.end)
    return {
        timeframe: pd.concat(
            [
                bars[timeframe],
                *(
                    item.compute(Context(data, bars, timeframe))
                    for item in features.values()
                    if timeframe in item.timeframes
                ),
            ],
            axis=1,
        )
        for timeframe in ALL
    }
