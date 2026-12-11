"""ICT/SMC building blocks on CLOSED candles: swings, structure breaks, FVGs, order blocks.

Every frame is a pandas DataFrame indexed 0..n-1 with columns
ts (UTC datetime of candle open), open, high, low, close, volume.
A swing point at bar i is only known at bar i + k (its confirmation bar), and
every function here respects that, so nothing uses future candles.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Swing:
    idx: int  # bar of the high/low itself
    price: float
    kind: str  # "high" or "low"
    confirmed_at: int  # first bar at which it is known


@dataclass(frozen=True)
class Break:
    idx: int  # bar whose close broke the level
    level: float
    swing_idx: int
    direction: str  # "bull" or "bear"
    kind: str  # "BOS" or "CHOCH"


@dataclass(frozen=True)
class Gap:
    """A fair value gap. idx is the third candle, the one that completes it."""

    idx: int
    low: float
    high: float
    direction: str  # "bull" or "bear"


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def swings(df: pd.DataFrame, k: int = 2) -> list[Swing]:
    """Fractal swings: a high higher than the k bars on each side (ties on the left allowed)."""
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    out: list[Swing] = []
    for i in range(k, len(df) - k):
        left_h, right_h = highs[i - k : i], highs[i + 1 : i + k + 1]
        if highs[i] >= left_h.max() and highs[i] > right_h.max():
            out.append(Swing(i, float(highs[i]), "high", i + k))
        left_l, right_l = lows[i - k : i], lows[i + 1 : i + k + 1]
        if lows[i] <= left_l.min() and lows[i] < right_l.min():
            out.append(Swing(i, float(lows[i]), "low", i + k))
    return out


def structure(df: pd.DataFrame, k: int = 2) -> tuple[str, list[Break]]:
    """Walk bar by bar. A close beyond the last confirmed swing is a break.

    Returns the current trend ("bull", "bear" or "none") and every break.
    A break against the current trend is a CHOCH; with it, a BOS.
    """
    sw = sorted(swings(df, k), key=lambda s: s.confirmed_at)
    closes = df["close"].to_numpy()
    trend = "none"
    breaks: list[Break] = []
    last_high: Swing | None = None
    last_low: Swing | None = None
    used_high = used_low = -1
    j = 0
    for i in range(len(df)):
        while j < len(sw) and sw[j].confirmed_at <= i:
            if sw[j].kind == "high":
                last_high = sw[j]
            else:
                last_low = sw[j]
            j += 1
        if last_high is not None and last_high.idx != used_high and closes[i] > last_high.price:
            kind = "BOS" if trend == "bull" else "CHOCH"
            breaks.append(Break(i, last_high.price, last_high.idx, "bull", kind))
            trend = "bull"
            used_high = last_high.idx
        elif last_low is not None and last_low.idx != used_low and closes[i] < last_low.price:
            kind = "BOS" if trend == "bear" else "CHOCH"
            breaks.append(Break(i, last_low.price, last_low.idx, "bear", kind))
            trend = "bear"
            used_low = last_low.idx
    return trend, breaks


def fvgs(df: pd.DataFrame, start: int = 2) -> list[Gap]:
    h = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    out: list[Gap] = []
    for i in range(max(2, start), len(df)):
        if lo[i] > h[i - 2]:
            out.append(Gap(i, float(h[i - 2]), float(lo[i]), "bull"))
        elif h[i] < lo[i - 2]:
            out.append(Gap(i, float(h[i]), float(lo[i - 2]), "bear"))
    return out


def order_block(df: pd.DataFrame, start: int, end: int, direction: str) -> tuple[float, float] | None:
    """Last opposite-colour candle in [start, end] before the displacement leg."""
    for i in range(end, start - 1, -1):
        o, c = df["open"].iat[i], df["close"].iat[i]
        if (direction == "bull" and c < o) or (direction == "bear" and c > o):
            return float(df["low"].iat[i]), float(df["high"].iat[i])
    return None


def equal_levels(points: list[Swing], tolerance: float) -> list[float]:
    """Prices where two or more swings sit within tolerance: resting liquidity."""
    prices = sorted(p.price for p in points)
    out: list[float] = []
    i = 0
    while i < len(prices):
        group = [prices[i]]
        while i + 1 < len(prices) and prices[i + 1] - group[0] <= tolerance:
            i += 1
            group.append(prices[i])
        if len(group) >= 2:
            out.append(float(np.mean(group)))
        i += 1
    return out


def untaken(levels: list[Swing], df: pd.DataFrame, now: int) -> list[Swing]:
    """Swings confirmed by `now` whose price hasn't been traded through since."""
    out = []
    for s in levels:
        if s.confirmed_at > now:
            continue
        after = df.iloc[s.idx + 1 : now + 1]
        if s.kind == "high" and (after.empty or after["high"].max() <= s.price):
            out.append(s)
        if s.kind == "low" and (after.empty or after["low"].min() >= s.price):
            out.append(s)
    return out
