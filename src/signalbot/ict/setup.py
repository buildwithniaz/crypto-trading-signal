"""The ICT 'sweep -> market structure shift -> FVG' model, with multi-timeframe filters.

LONG (shorts are the same rules on a price-mirrored chart, see `mirror`):
  1. 4H structure is bullish (HTF bias).
  2. A trigger candle (1H since 2026-12-16, 15m before) swept sell-side liquidity in the last 24 candles
     (previous day/week low, Asian session low, 1H swing low, equal lows or a trigger-candle swing low)
     and closed back above it.
  3. After the sweep low, a trigger-candle close broke the swing high that led into the sweep
     (MSS/CHOCH) in one of the last 3 closed candles, with displacement >= 1.5 ATR and
     volume at least average.
  4. That leg left a bullish fair value gap that hasn't been filled. Entry = its midpoint (CE).
  5. Entry is in the discount half of the 1H dealing range (last 72 hours).
  6. Stop below the sweep low (+0.1 ATR). Stop distance 0.4%-6%.
  7. Targets are real liquidity above: trigger-candle/1H swing highs not yet taken, equal highs,
     previous day/week high, dealing-range high. At least one of TP1-TP3 must pay >= 2R
     after fees and slippage.
Only closed candles are used.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from signalbot.ict import structure as st

ROUND_TRIP_COST = 0.0014  # 2 x 0.05% taker fee + 2 x 0.02% slippage, as a fraction of price
TRIGGER = "1h"  # timeframe of the sweep, MSS and FVG (15m until 2026-12-16)
SWEEP_WINDOW = 24  # trigger candles (24 hours on 1H)
MSS_FRESH = 3  # MSS must be in the last 3 closed trigger candles
MIN_STOP, MAX_STOP = 0.004, 0.06
MIN_BEST_R = 2.0
MAX_WATCH_ATR = 3.0  # a developing setup is only listed if its MSS level is this close


@dataclass(frozen=True)
class Level:
    name: str
    price: float
    known_at: pd.Timestamp


@dataclass
class Candidate:
    direction: str  # "LONG" / "SHORT"
    entry_low: float
    entry_high: float
    entry: float
    stop: float
    targets: list[tuple[str, float]]
    target_r: list[float]  # net R per target after costs
    swept: list[str]
    sweep_price: float
    sweep_ts: pd.Timestamp
    mss_level: float
    mss_ts: pd.Timestamp
    mss_kind: str
    fvg_ts: pd.Timestamp
    order_block: tuple[float, float] | None
    range_low: float
    range_high: float
    equilibrium: float
    ote: bool
    bias_4h: str
    bias_1d: str
    trend_1h: str
    rvol: float
    displacement_atr: float
    atr15: float
    data_ts: pd.Timestamp  # open time of the last closed trigger candle used
    tf: str = "15m"  # trigger timeframe label, such as 1H
    checklist: dict[str, str] = field(default_factory=dict)

    @property
    def risk_pct(self) -> float:
        return abs(self.entry - self.stop) / abs(self.entry)

    @property
    def best_r(self) -> float:
        return max(self.target_r[:3]) if self.target_r else 0.0


@dataclass
class Watch:
    """A developing setup for PRE-ALERTs: everything but the structure shift."""

    direction: str
    swept: list[str]
    sweep_price: float
    trigger: float  # a trigger-candle close beyond this would be the MSS
    price: float
    atr: float = 0.0
    tf: str = "15m"

    @property
    def distance_atr(self) -> float:
        return abs(self.trigger - self.price) / self.atr if self.atr else float("inf")


@dataclass
class Result:
    candidate: Candidate | None = None
    watch: Watch | None = None
    reason: str = ""


def mirror(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["open"], out["close"] = -df["open"], -df["close"]
    out["high"], out["low"] = -df["low"], -df["high"]
    return out


def bar_label(frame: pd.DataFrame) -> str:
    """'15m' or '1H', from the spacing of the candles."""
    step = frame["ts"].iat[1] - frame["ts"].iat[0]
    return "1H" if step == pd.Timedelta(hours=1) else f"{int(step / pd.Timedelta(minutes=1))}m"


def change_4h(frame: pd.DataFrame) -> float:
    n = int(pd.Timedelta(hours=4) / (frame["ts"].iat[-1] - frame["ts"].iat[-2]))
    return float(frame["close"].iat[-1] / frame["close"].iat[-1 - n] - 1)


def _trend_word(trend: str, short: bool) -> str:
    if trend == "none":
        return "unclear"
    bull = (trend == "bull") != short
    return "bullish" if bull else "bearish"


def _liquidity_below(f15: pd.DataFrame, f1h: pd.DataFrame, f1d: pd.DataFrame, short: bool) -> list[Level]:
    hi = "high" if short else "low"  # name only: in mirrored space it's always the low
    side = "high" if short else "low"
    out: list[Level] = []
    day_len = pd.Timedelta(days=1)
    if len(f1d) >= 2:
        d = f1d.iloc[-1]
        out.append(Level(f"previous day {side} (PD{side[0].upper()})", float(d["low"]), d["ts"] + day_len))
        week_start = f1d["ts"].iat[-1].normalize() - pd.Timedelta(days=f1d["ts"].iat[-1].weekday())
        prev_week = f1d[(f1d["ts"] >= week_start - pd.Timedelta(days=7)) & (f1d["ts"] < week_start)]
        if len(prev_week) >= 5:
            out.append(Level(f"previous week {side} (PW{side[0].upper()})", float(prev_week["low"].min()), week_start))
    day0 = f15["ts"].iat[-1].normalize()
    asia = f15[(f15["ts"] >= day0) & (f15["ts"] < day0 + pd.Timedelta(hours=6))]
    if len(asia) == pd.Timedelta(hours=6) / (f15["ts"].iat[-1] - f15["ts"].iat[-2]):
        out.append(Level(f"Asian session {side}", float(asia["low"].min()), day0 + pd.Timedelta(hours=6)))
    for s in st.swings(f1h, 3):
        if s.kind == "low" and s.confirmed_at < len(f1h):
            out.append(Level(f"1H swing {side}", s.price, f1h["ts"].iat[s.confirmed_at] + pd.Timedelta(hours=1)))
    lows15 = [s for s in st.swings(f15, 3) if s.kind == "low"]
    a = float(st.atr(f15).iat[-1])
    for p in st.equal_levels(lows15[-20:], 0.1 * a):
        known = f15["ts"].iat[max(s.confirmed_at for s in lows15 if abs(s.price - p) <= 0.1 * a)]
        out.append(Level(f"equal {side}s", p, known))
    for s in lows15:
        out.append(Level(f"{bar_label(f15)} swing {side}", s.price, f15["ts"].iat[s.confirmed_at]))
    del hi
    return out


def _targets(f15, f1h, f1d, entry, risk, range_high, after_idx, short) -> list[tuple[str, float]]:
    side = "low" if short else "high"
    cands: list[tuple[str, float]] = []
    for s in st.untaken([s for s in st.swings(f15, 3) if s.kind == "high"], f15, len(f15) - 1):
        cands.append((f"{bar_label(f15)} swing {side}", s.price))
    for s in st.untaken([s for s in st.swings(f1h, 3) if s.kind == "high"], f1h, len(f1h) - 1):
        cands.append((f"1H swing {side}", s.price))
    highs15 = [s for s in st.swings(f15, 3) if s.kind == "high"][-20:]
    a = float(st.atr(f15).iat[-1])
    for p in st.equal_levels(highs15, 0.1 * a):
        cands.append((f"equal {side}s", p))
    if len(f1d) >= 1:
        cands.append((f"previous day {side}", float(f1d["high"].iat[-1])))
    cands.append((f"1H range {side}", range_high))
    del after_idx
    # a target must pay at least 1R after costs: a 0.6R TP1 only moves the stop to entry too early
    floor = entry + risk + abs(entry) * ROUND_TRIP_COST
    cands = sorted((n, p) for n, p in cands if p >= floor)
    cands.sort(key=lambda x: x[1])
    out: list[tuple[str, float]] = []
    for name, p in cands:
        if out and p - out[-1][1] < 0.5 * risk:
            continue
        out.append((name, p))
    return out[:5]


def find_long(
    f15: pd.DataFrame, f1h: pd.DataFrame, f4h: pd.DataFrame, f1d: pd.DataFrame, short: bool = False
) -> Result:
    """Everything is in 'long space'; `short` only changes the words used."""
    last = len(f15) - 1
    if last < 120 or len(f1h) < 80 or len(f4h) < 60:
        return Result(reason="not enough history")
    trend4h, _ = st.structure(f4h, 2)
    trend1d, _ = st.structure(f1d, 2)
    trend1h, _ = st.structure(f1h, 2)
    if trend4h != "bull":
        return Result(reason="4H trend unclear" if trend4h == "none" else "4H bias conflict")

    atr15 = st.atr(f15)
    a = float(atr15.iat[-1])
    lows = f15["low"].to_numpy()
    closes = f15["close"].to_numpy()
    levels = _liquidity_below(f15, f1h, f1d, short)

    # 2. the sweep: lowest valid sweep in the window
    best: tuple[int, list[str], float] | None = None
    for j in range(last - SWEEP_WINDOW + 1, last + 1):
        names = []
        for lv in levels:
            if lv.known_at > f15["ts"].iat[j]:
                continue
            if not (lows[j] < lv.price and closes[j] > lv.price):
                continue
            since = f15[(f15["ts"] >= lv.known_at) & (f15.index < j)]
            if not since.empty and since["low"].min() < lv.price:
                continue  # already taken earlier: no liquidity left there
            names.append(lv.name)
        if names and (best is None or lows[j] < best[2]):
            best = (j, sorted(set(names)), float(lows[j]))
    if best is None:
        return Result(reason="no liquidity sweep")
    j, swept, _ = best
    low_idx = j + int(f15["low"].iloc[j:].to_numpy().argmin())
    sweep_low = float(lows[low_idx])
    if low_idx != j and sweep_low < best[2]:
        # price kept falling after the sweep: use the true low, still must be before the MSS
        pass

    # 3. the structure shift
    prior_highs = [s for s in st.swings(f15, 2) if s.kind == "high" and s.idx < low_idx and s.idx >= low_idx - 40]
    if not prior_highs:
        return Result(reason="no swing high before the sweep")
    ref = prior_highs[-1]
    mss = None
    for m in range(low_idx + 1, last + 1):
        if closes[m] > ref.price:
            mss = m
            break
    price = float(closes[-1])
    if mss is None:
        if low_idx >= last - 8 and price > sweep_low:
            w = Watch("SHORT" if short else "LONG", swept, sweep_low, ref.price, price, a, bar_label(f15))
            if w.distance_atr <= MAX_WATCH_ATR:
                return Result(watch=w, reason="waiting for MSS")
            return Result(reason="swept, but MSS level is far away")
        return Result(reason="no MSS/CHOCH")
    if mss < last - MSS_FRESH + 1:
        return Result(reason="MSS too old (not fresh)")
    disp = (closes[mss] - sweep_low) / a
    if disp < 1.5:
        return Result(reason="weak displacement")
    vol = f15["volume"].to_numpy()
    base = vol[max(0, mss - 20) : mss].mean()
    rvol = float(vol[mss] / base) if base > 0 else 0.0
    if rvol < 1.0:
        return Result(reason="no volume confirmation")

    # 4. the FVG left by the displacement leg
    gaps = [g for g in st.fvgs(f15, low_idx + 2) if g.direction == "bull" and g.idx <= last and g.low > sweep_low]
    live = [g for g in gaps if g.idx == last or f15["low"].iloc[g.idx + 1 :].min() > g.low]
    if not live:
        return Result(reason="no unfilled FVG")
    near = [g for g in live if mss - 1 <= g.idx <= mss + 1]
    gap = (near or live)[-1]
    entry = (gap.low + gap.high) / 2
    stop = sweep_low - 0.1 * a
    risk = entry - stop
    if price <= stop:
        return Result(reason="invalidated")
    risk_pct = risk / abs(entry)
    if risk_pct < MIN_STOP:
        return Result(reason="stop too tight for costs")
    if risk_pct > MAX_STOP:
        return Result(reason="stop too wide")

    # 5. premium / discount on the 1H dealing range
    rng = f1h.iloc[-72:]
    r_hi, r_lo = float(rng["high"].max()), float(rng["low"].min())
    eq = (r_hi + r_lo) / 2
    if entry > eq:
        return Result(reason="entry in premium (long) / discount (short)")
    retr = (r_hi - entry) / (r_hi - r_lo) if r_hi > r_lo else 0.0
    ote = 0.62 <= retr <= 0.79

    # 7. targets and reward
    targets = _targets(f15, f1h, f1d, entry, risk, r_hi, mss, short)
    cost = abs(entry) * ROUND_TRIP_COST
    target_r = [(p - entry - cost) / risk for _, p in targets]
    if not targets or max(target_r[:3]) < MIN_BEST_R:
        return Result(reason="risk-to-reward below 2R")
    if price >= targets[0][1]:
        return Result(reason="price already at TP1")

    ob = st.order_block(f15, max(low_idx - 3, 0), mss, "bull")
    d = "SHORT" if short else "LONG"
    cand = Candidate(
        direction=d,
        entry_low=gap.low,
        entry_high=gap.high,
        entry=entry,
        stop=stop,
        targets=targets,
        target_r=target_r,
        swept=swept,
        sweep_price=sweep_low,
        sweep_ts=f15["ts"].iat[low_idx],
        mss_level=ref.price,
        mss_ts=f15["ts"].iat[mss],
        mss_kind="CHOCH" if trend1h != "bull" else "MSS",
        fvg_ts=f15["ts"].iat[gap.idx - 1],
        order_block=ob,
        range_low=r_lo,
        range_high=r_hi,
        equilibrium=eq,
        ote=ote,
        bias_4h=_trend_word(trend4h, short),
        bias_1d=_trend_word(trend1d, short),
        trend_1h=_trend_word(trend1h, short),
        rvol=rvol,
        displacement_atr=disp,
        atr15=a,
        data_ts=f15["ts"].iat[-1],
        tf=bar_label(f15),
    )
    cand.checklist = {
        "HTF trend (4H)": "Verified",
        "Daily trend": "Agrees" if trend1d == "bull" else "Not aligned (" + cand.bias_1d + ")",
        "Liquidity sweep": "Verified",
        f"CHOCH / MSS ({cand.tf})": "Verified",
        "Displacement": f"Verified ({disp:.1f} ATR)",
        "FVG": "Verified",
        "Order block": "Found" if ob else "None",
        "Premium / Discount": "Verified" + (" (OTE)" if ote else ""),
        "Volume": f"Verified ({rvol:.1f}x avg)",
        "Risk-to-Reward": f"{cand.best_r:.1f}R best of TP1-3",
        "Stop loss": "Defined",
        "Invalidation": "Defined",
    }
    return Result(candidate=cand)


def _unmirror(c: Candidate) -> Candidate:
    c.entry_low, c.entry_high = -c.entry_high, -c.entry_low
    c.entry, c.stop = -c.entry, -c.stop
    c.targets = [(n, -p) for n, p in c.targets]
    c.sweep_price, c.mss_level = -c.sweep_price, -c.mss_level
    if c.order_block:
        c.order_block = (-c.order_block[1], -c.order_block[0])
    c.range_low, c.range_high = -c.range_high, -c.range_low
    c.equilibrium = -c.equilibrium
    return c


def analyse(frames: dict[str, pd.DataFrame]) -> list[Result]:
    """Both directions for one coin. Returns [long_result, short_result]."""
    f15 = frames["trigger"] if "trigger" in frames else frames["15m"]
    f1h, f4h, f1d = frames["1h"], frames["4h"], frames["1d"]
    long = find_long(f15, f1h, f4h, f1d)
    short = find_long(mirror(f15), mirror(f1h), mirror(f4h), mirror(f1d), short=True)
    if short.candidate:
        short.candidate = _unmirror(short.candidate)
    if short.watch:
        w = short.watch
        w.sweep_price, w.trigger, w.price = -w.sweep_price, -w.trigger, -w.price
    return [long, short]
