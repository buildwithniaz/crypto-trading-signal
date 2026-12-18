"""Playbook (PB) strategy: the user's "SMC Supply & Demand Reversal Playbook (Long and Short)" as fixed rules.

A second, separate strategy next to the ICT setup. Same rules as the backtest in D:\\crypto-ict-test\\pb
(PLAN-pb.md, sha256 9bef957e...). It never changes the ICT strategy: its signals carry strategy='PB', their own
label, their own limits and their own performance reports.

LONG: price sweeps an obvious 2h high, a 2h close breaks the last higher low (bearish MSS), the drop leaves a
bearish FVG above and reaches a fresh 4h demand zone in the discount half of the swing. Limit buy at the zone top;
TP1-TP3 at 25/50/70% of the way to TP4 = the FVG middle; stop = a 2h close below the zone bottom.
SHORT is the same code on a mirrored chart (prices negated, highs and lows swapped).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from signalbot.ict.sessions import dhaka
from signalbot.ict.setup import ROUND_TRIP_COST
from signalbot.ict.store import iso, parse
from signalbot.ict.structure import structure

STRATEGY = "PB"
NAME = "SMC Zone Reversal (playbook)"
H2 = timedelta(hours=2)
H4_NS = 4 * 3600 * 10**9
H2_NS = 2 * 3600 * 10**9
ZONE_LIFE = 120          # 4h candles (20 days)
SWEEP_WINDOW = 24        # 2h candles (2 days)
SWING_BACK = 40          # 2h candles before the sweep for the MSS reference
RANGE_BACK = 60          # 2h candles before the sweep for premium/discount
NEAR_ATR = 1.0           # zone edge at most this many 4h ATRs from the close
MIN_RR_TP3 = 2.0
TP_FRACTIONS = (0.25, 0.50, 0.70, 1.0)
RISK_MULT = 1.5          # 1R = 1.5 x |entry - stop level| (the playbook's sizing)
VALID_FOR = timedelta(hours=12)
STALL_CLOSES = 6         # 2h closes after the fill without TP1 -> close
MAX_HOLD = timedelta(hours=96)
MAX_SAME_SIDE = 2
NEWS_HOURS = 4
DAILY_BREAK_DAYS = 10
LABEL = ("🧪 PLAYBOOK SETUP (SMC zone reversal, 4H/2H) — separate from the ICT signals. "
         "Backtest 2023–2025: 34 trades, −0.29R each, no edge. Check it yourself; never risk money you need.")


# ---------------- rules (pure, on numpy arrays of closed candles) ----------------
def arrays(df: pd.DataFrame) -> dict:
    t = df["ts"].dt.tz_convert(None).to_numpy().astype("datetime64[ns]").astype(np.int64)
    return dict(t=t, o=df["open"].to_numpy(float),
                h=df["high"].to_numpy(float), l=df["low"].to_numpy(float), c=df["close"].to_numpy(float))


def mirror(a: dict) -> dict:
    return dict(t=a["t"], o=-a["o"], h=-a["l"], l=-a["h"], c=-a["c"])


def atr(a: dict, n: int = 14) -> np.ndarray:
    h, l, c = a["h"], a["l"], a["c"]
    pc = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h - l, np.fmax(np.abs(h - pc), np.abs(l - pc)))
    out = np.full(len(tr), np.nan)
    alpha, s = 1 / n, np.nan
    for i, x in enumerate(tr):
        if np.isnan(x):
            continue
        s = x if np.isnan(s) else s + alpha * (x - s)
        if i >= n:
            out[i] = s
    return out


def swings(h: np.ndarray, l: np.ndarray, k: int = 2) -> list[tuple[int, float, str, int]]:
    """Fractal swings: (index, price, 'high'/'low', index where it is confirmed)."""
    out = []
    for i in range(k, len(h) - k):
        if h[i] >= h[i - k:i].max() and h[i] > h[i + 1:i + k + 1].max():
            out.append((i, float(h[i]), "high", i + k))
        if l[i] <= l[i - k:i].min() and l[i] < l[i + 1:i + k + 1].min():
            out.append((i, float(l[i]), "low", i + k))
    return out


def demand_zones(f4: dict) -> list[dict]:
    """Fresh demand zones as of the last 4h candle: base of 1-4 small candles before a 1-3 candle impulse of
    >= 2 ATR that breaks the prior 10-candle high; thickness <= 1.5 ATR; untouched since; merged if overlapping."""
    o, h, l, c, t = f4["o"], f4["h"], f4["l"], f4["c"], f4["t"]
    n = len(c)
    a = atr(f4)
    if n < 30:
        return []
    body, rng = np.abs(c - o), h - l
    small = (rng > 0) & (body <= 0.5 * rng)
    gapfree = np.r_[False, np.diff(t) == H4_NS]
    births, used = [], set()
    for i in range(14, n):
        if not np.isfinite(a[i]):
            continue
        for length in (1, 2, 3):
            s = i - length + 1
            if s - 10 < 0 or not gapfree[s - 10:i + 1].all():
                break
            if not all(c[x] > o[x] for x in range(s, i + 1)):
                break
            if c[i] - o[s] < 2.0 * a[i] or c[i] <= h[s - 10:s].max():
                continue
            k = 0
            while k < 4 and s - 1 - k >= 0 and small[s - 1 - k]:
                k += 1
            if k == 0:
                break
            b0 = s - k
            if b0 in used:
                break
            far, near = l[b0:s].min(), np.maximum(o[b0:s], c[b0:s]).max()
            if not (0 < near - far <= 1.5 * a[i]):
                break
            used.add(b0)
            births.append((i, far, near))
            break
    active: list[dict] = []
    for i, far, near in births:
        active = [z for z in active if (z["touch"] is None or z["touch"] > i) and i - z["i"] < ZONE_LIFE]
        gap = 0.25 * a[i]
        for z in [z for z in active if z["far"] - near < gap and far - z["near"] < gap]:
            far, near = min(far, z["far"]), max(near, z["near"])
            active.remove(z)
        hit = np.flatnonzero(l[i + 1:] <= near)
        active.append(dict(i=i, far=float(far), near=float(near), known=int(t[i] + H4_NS),
                           touch=(i + 1 + int(hit[0])) if len(hit) else None))
    return [z for z in active if z["touch"] is None and n - 1 - z["i"] < ZONE_LIFE]


def find_long(f2: dict, f4: dict, zones: list[dict] | None = None, a4_last: float | None = None) -> dict | None:
    """A LONG setup at the last closed 2h candle, or None (prices in the given, maybe mirrored, space)."""
    h, l, c, t = f2["h"], f2["l"], f2["c"], f2["t"]
    n = len(c)
    if n < RANGE_BACK + SWEEP_WINDOW + 10:
        return None
    a4l = float(atr(f4)[-1]) if a4_last is None else a4_last
    if not np.isfinite(a4l):
        return None
    now, close = int(t[-1] + H2_NS), float(c[-1])
    zones = demand_zones(f4) if zones is None else zones
    cand = []
    for z in zones:
        if not (0 < close - z["near"] <= NEAR_ATR * a4l):
            continue
        since = t + H2_NS > z["known"]
        if since.any() and l[since].min() <= z["near"]:
            continue
        cand.append(z)
    if not cand:
        return None
    zone = max(cand, key=lambda z: z["near"])
    a2 = atr(f2)
    if not np.isfinite(a2[-1]):
        return None
    sw = swings(h, l, 2)
    highs = [(i, p, ca) for i, p, kind, ca in sw if kind == "high"]
    levels = [(p, ca) for i, p, ca in highs]
    hp = sorted(highs, key=lambda x: x[1])
    for x, y in zip(hp, hp[1:]):
        if y[1] - x[1] <= 0.1 * a2[-1]:
            levels.append(((x[1] + y[1]) / 2, max(x[2], y[2])))
    best = None
    for j in range(n - SWEEP_WINDOW, n):
        for p, ca in levels:
            if ca > j - 1 or not (h[j] > p and c[j] < p):
                continue
            if ca + 1 <= j - 1 and h[ca + 1:j].max() > p:
                continue
            if best is None or h[j] > h[best]:
                best = j
            break
    if best is None:
        return None
    s_idx = best + int(np.argmax(h[best:]))
    s_high = float(h[s_idx])
    lows = [(i, p) for i, p, kind, ca in sw if kind == "low" and s_idx - SWING_BACK <= i < s_idx and ca <= s_idx]
    if not lows:
        return None
    ref = lows[-1][1]
    mss = next((m for m in range(s_idx + 1, n) if c[m] < ref), None)
    if mss is None:
        return None
    gaps = []
    for k in range(s_idx + 2, n):
        if h[k] < l[k - 2]:
            g_lo, g_hi = float(h[k]), float(l[k - 2])
            if k == n - 1 or h[k + 1:].max() < g_hi:
                gaps.append((g_lo, g_hi))
    if not gaps:
        return None
    g_lo, g_hi = max(gaps, key=lambda g: g[1])
    tp4 = (g_lo + g_hi) / 2
    entry, stop_level = zone["near"], zone["far"]
    if tp4 <= entry or stop_level >= entry:
        return None
    lo0 = float(l[max(0, s_idx - RANGE_BACK):s_idx].min())
    if entry >= (lo0 + s_high) / 2:
        return None
    d = entry - stop_level
    tps = [entry + f * (tp4 - entry) for f in TP_FRACTIONS]
    if tps[2] - entry < MIN_RR_TP3 * d:
        return None
    return dict(entry=float(entry), stop_level=float(stop_level), tps=[float(x) for x in tps],
                zone_known=zone["known"], zone_top=zone["near"], zone_bottom=zone["far"], sweep=s_high,
                sweep_ts=int(t[s_idx]), mss_ts=int(t[mss]), mss_level=float(ref), fvg=(g_lo, g_hi),
                signal_ts=now, price=close)


def find(f2: dict, f4: dict, short: bool, zones: list[dict] | None = None, a4_last: float | None = None) -> dict | None:
    """Both sides through the LONG code; returned prices are real prices. For a short, zones must come from
    demand_zones(mirror(f4))."""
    if not short:
        return find_long(f2, f4, zones, a4_last)
    r = find_long(mirror(f2), mirror(f4), zones, a4_last)
    if r is None:
        return None
    r.update(entry=-r["entry"], stop_level=-r["stop_level"], tps=[-x for x in r["tps"]],
             zone_top=-r["zone_bottom"], zone_bottom=-r["zone_top"], sweep=-r["sweep"],
             mss_level=-r["mss_level"], fvg=(-r["fvg"][1], -r["fvg"][0]), price=-r["price"])
    return r


def daily_blocks(trend: str, last_break_age_days: float, short: bool) -> bool:
    """No trade against a daily structure trend whose last break is under 10 days old."""
    return trend == ("bull" if short else "bear") and last_break_age_days < DAILY_BREAK_DAYS


# ---------------- live wrapper ----------------
@dataclass
class Setup:
    direction: str
    entry: float
    stop_level: float
    tps: list[float]
    zone: tuple[float, float]   # (bottom, top)
    sweep: float
    sweep_ts: pd.Timestamp
    mss_ts: pd.Timestamp
    mss_level: float
    fvg: tuple[float, float]
    data_ts: pd.Timestamp       # open time of the last closed 2h candle

    @property
    def unit(self) -> float:
        return RISK_MULT * abs(self.entry - self.stop_level)

    @property
    def target_r(self) -> list[float]:
        return [abs(tp - self.entry) / self.unit for tp in self.tps]

    @property
    def rr_plain(self) -> list[float]:  # against the distance to the stop level, as the playbook writes it
        return [abs(tp - self.entry) / abs(self.entry - self.stop_level) for tp in self.tps]


def analyse(f2: pd.DataFrame, f4: pd.DataFrame, f1d: pd.DataFrame, now: datetime) -> list[Setup]:
    """Setups at the last closed 2h candle, both directions, after the daily trend filter."""
    if len(f2) < 300 or len(f4) < 60:
        return []
    a2, a4 = arrays(f2.iloc[-300:]), arrays(f4.iloc[-200:])
    trend, brk = structure(f1d, 2) if len(f1d) >= 30 else ("none", [])
    age = 99.0
    if brk:
        closed = f1d["ts"].iat[brk[-1].idx] + pd.Timedelta(days=1)
        age = (pd.Timestamp(now) - closed) / pd.Timedelta(days=1)
    out = []
    for short in (False, True):
        f4s = mirror(a4) if short else a4
        r = find(a2, a4, short, demand_zones(f4s), float(atr(f4s)[-1]))
        if r is None or daily_blocks(trend, age, short):
            continue
        ts = lambda ns: pd.Timestamp(ns, tz="UTC")  # noqa: E731
        out.append(Setup("SHORT" if short else "LONG", r["entry"], r["stop_level"], r["tps"],
                         (r["zone_bottom"], r["zone_top"]), r["sweep"], ts(r["sweep_ts"]), ts(r["mss_ts"]),
                         r["mss_level"], r["fvg"], f2["ts"].iat[-1]))
    return out


def setup_key(symbol: str, s: Setup) -> str:
    """One signal per zone: the zone's edges identify it."""
    return f"PB|{symbol}|{s.direction}|{s.zone[0]:.10g}|{s.zone[1]:.10g}"


# ---------------- tracking on 1m candles ----------------
@dataclass
class Event:
    what: str
    extra: str = ""
    at: datetime | None = None


def _two_hour_closes(since: datetime, until: datetime) -> int:
    """2h closes (even UTC hours) in (since, until]."""
    step = H2.total_seconds()
    return int(until.timestamp() // step) - int(since.timestamp() // step)


def step(row: sqlite3.Row | dict, candles: pd.DataFrame) -> tuple[dict, list[Event]]:
    """Advance one PB signal over new closed 1m candles (rules of PLAN-pb.md). Returns changed fields, events.

    - Pending: cancelled after 12h, or if TP1 is reached after price has been on the zone side of TP1.
    - Fills when price touches the entry. 25% off at each target. Before TP2 the only stop is a 2h CLOSE beyond the
      stop level (closed at that close); after TP2 a price stop at entry, after TP3 at TP1.
    - Six 2h closes after the fill without TP1, or 96 hours: closed at that 2h close.
    - 1R = 1.5 x |entry - stop level|; results after round-trip costs.
    """
    s = dict(row)
    d = 1 if s["direction"] == "LONG" else -1
    tps = [px for _, px in (json.loads(s["targets"]) if isinstance(s["targets"], str) else s["targets"])]
    entry, level = s["entry"], s["stop"]
    unit = RISK_MULT * abs(entry - level)
    cost_r = abs(entry) * ROUND_TRIP_COST / unit
    details = json.loads(s["details"]) if isinstance(s["details"], str) else dict(s["details"])
    inside = bool(details.get("inside_tp1"))
    valid_until = parse(s["valid_until"])
    events: list[Event] = []
    t = None

    def close_trade(price: float, reason: str, text: str) -> None:
        total = s["realised_r"] + s["remaining"] * (price - entry) * d / unit - cost_r
        s.update(status="closed", closed_at=iso(t), result_r=total, remaining=0.0, close_reason=reason)
        events.append(Event(text, f"Result for the tracked plan: {total:+.2f}R after costs.", t))

    for _, c in candles.iterrows():
        t = c["ts"].to_pydatetime()
        end = t + timedelta(minutes=1)
        fav, adv = (c["high"], c["low"]) if d == 1 else (c["low"], c["high"])
        if s["status"] == "pending":
            if t >= valid_until:
                s.update(status="cancelled", closed_at=iso(t), close_reason="expired: entry not filled in 12h")
                events.append(Event("⌛ Playbook signal expired — entry not filled in 12h. Don't enter now.", at=t))
                break
            if (adv - entry) * d <= 0:
                s.update(status="active", filled_at=iso(t), remaining=1.0, realised_r=0.0, stop_now=None)
                events.append(Event("✅ Entry reached — the limit order would be filled now.",
                                    f"Entry {entry:.6g}. Stop: a 2h candle CLOSE {'below' if d == 1 else 'above'} "
                                    f"{level:.6g}.", t))
            elif inside and (fav - tps[0]) * d >= 0:
                s.update(status="cancelled", closed_at=iso(t), close_reason="TP1 reached before entry")
                events.append(Event("🚫 Cancelled — price turned and reached TP1 without filling. Don't chase.", at=t))
                break
            else:
                if (adv - tps[0]) * d < 0 and not inside:
                    inside = True
                    details["inside_tp1"] = True
                    s["details"] = json.dumps(details, default=str)
                continue
        if s["status"] != "active":
            continue
        sl = s["stop_now"]
        if sl is not None and (adv - sl) * d <= 0:
            close_trade(sl, "trailed stop", "🛡 Trailed stop hit.")
            break
        while s["tp_hits"] < 4 and (fav - tps[s["tp_hits"]]) * d >= 0:
            k = s["tp_hits"]
            s["realised_r"] += 0.25 * (tps[k] - entry) * d / unit
            s["remaining"] = max(0.0, s["remaining"] - 0.25)
            s["tp_hits"] = k + 1
            tip = {0: "Suggestion: take 25% off; the stop stays the 2h close rule.",
                   1: f"Suggestion: take 25% off and move the stop to entry ({entry:.6g}).",
                   2: f"Suggestion: take 25% off and move the stop to TP1 ({tps[0]:.6g}).",
                   3: "Final target: close the rest."}[k]
            if k == 1:
                s["stop_now"] = entry
            elif k == 2:
                s["stop_now"] = tps[0]
            events.append(Event(f"🎯 TP{k + 1} reached ({tps[k]:.6g}).", tip, t))
        if s["remaining"] <= 1e-9:
            total = s["realised_r"] - cost_r
            s.update(status="closed", closed_at=iso(t), result_r=total, close_reason="all targets")
            events.append(Event("🏁 TP4 reached. Trade complete.", f"Result for the tracked plan: {total:+.2f}R after costs.", t))
            break
        if end.minute == 0 and end.hour % 2 == 0:  # this 1m candle ends a 2h candle
            filled = parse(s["filled_at"])
            closes = _two_hour_closes(filled, end)
            if s["tp_hits"] < 2 and (c["close"] - level) * d < 0:
                close_trade(c["close"], "2h close beyond the stop level",
                            f"🛑 Stop: a 2h candle closed {'below' if d == 1 else 'above'} {level:.6g}. Close the trade.")
                break
            if s["tp_hits"] == 0 and closes >= STALL_CLOSES:
                close_trade(c["close"], "no TP1 after 6 2h candles", "⏱ No TP1 after six 2h candles — close at market.")
                break
            if end - filled >= MAX_HOLD:
                close_trade(c["close"], "96h time exit", "⏱ 96 hours passed — close at market.")
                break
    if len(candles):
        s["checked_to"] = iso(candles["ts"].iat[-1].to_pydatetime() + timedelta(minutes=1))
    keys = row.keys() if hasattr(row, "keys") else row
    changed = {k: v for k, v in s.items() if k in keys and row[k] != v}
    return changed, events


# ---------------- messages ----------------
def _p(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.6g}"


def coin(symbol: str) -> str:
    return symbol.split(":")[0]


def signal_text(symbol: str, s: Setup, price: float | None, now: datetime, valid_until: datetime,
                news: str, btc: str) -> tuple[str, str]:
    """(photo caption, detail text)."""
    arrow = "🟢 LONG (BUY)" if s.direction == "LONG" else "🔴 SHORT (SELL)"
    above = s.direction == "SHORT"
    tps = "\n".join(f"TP{k}: {_p(px)}   (R:R {r:.1f})" for k, (px, r) in enumerate(zip(s.tps, s.rr_plain), 1))
    caption = (
        f"📘 PLAYBOOK · {coin(symbol)}\n{arrow}\n\n"
        f"ENTRY (limit)\n{_p(s.entry)}\n\n"
        f"TARGETS\n{tps}\n\n"
        f"STOP\n2h candle CLOSE {'above' if above else 'below'} {_p(s.stop_level)}, then close manually\n"
        f"(size for 1.5× the distance: {abs(s.entry - s.stop_level) / s.entry * 1.5:.2%})\n\n"
        f"Valid until {dhaka(valid_until)} · cancel if TP1 is reached first\n"
        f"Now {_p(price)} · sent {dhaka(now)}\n\n{LABEL}\nDetails in the reply below ⤵️"
    )
    zone = "Supply" if above else "Demand"
    rr = " / ".join(f"{x:.1f}" for x in s.rr_plain[1:])
    detail = (
        f"📘 {coin(symbol)} {s.direction} — playbook checklist (4H zone / 2H confirmation)\n\n"
        f"1) {zone} zone (4H, fresh): {_p(s.zone[0])} – {_p(s.zone[1])}\n"
        f"2) Liquidity sweep: 2H wick {'below' if above else 'above'} an obvious "
        f"{'low' if above else 'high'} at {_p(s.sweep)} ({dhaka(s.sweep_ts.to_pydatetime())}), closed back inside\n"
        f"3) {'Bullish' if above else 'Bearish'} MSS: 2H close {'above' if above else 'below'} {_p(s.mss_level)} "
        f"({dhaka(s.mss_ts.to_pydatetime())})\n"
        f"4) {'Bullish' if above else 'Bearish'} FVG left {'below' if above else 'above'}: "
        f"{_p(min(s.fvg))} – {_p(max(s.fvg))}; TP4 = its middle\n"
        f"5) Entry in the {'premium' if above else 'discount'} half of the swing\n"
        f"6) R:R to the stop level at TP2 / TP3 / TP4: {rr} (TP3 ≥ 2.0 required)\n"
        f"Daily trend filter: passed · News: {news}\nBTC: {btc}\n\n"
        f"Management: 25% off at each TP; after TP2 stop to entry; after TP3 stop to TP1.\n"
        f"Exit early: no TP1 after six 2H candles, or 96 hours in the trade.\n"
        f"R values: 1R = 1.5 × the distance to the stop level, after 0.14% costs.\n"
        f"Data: Binance USDT-M futures, last closed 2H candle {dhaka(s.data_ts.to_pydatetime())} (open time).\n"
        f"Breaker blocks and trendlines are not used by the bot (too subjective to code). "
        f"Re-check the chart before entering. Nothing is guaranteed."
    )
    return caption, detail


def update_text(symbol: str, direction: str, what: str, extra: str = "") -> str:
    return f"📘 PLAYBOOK {coin(symbol)} {direction} — {what}" + (f"\n{extra}" if extra else "")


def draw(symbol: str, f2: pd.DataFrame, s: Setup, path: Path, bars: int = 90) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    df = f2.iloc[-bars:].reset_index(drop=True)
    n = len(df)
    right = n + 18
    fig, ax = plt.subplots(figsize=(7.2, 9.0), dpi=120)
    for i, r in df.iterrows():
        col = "#089981" if r["close"] >= r["open"] else "#f23645"
        ax.vlines(i, r["low"], r["high"], color=col, lw=1.0, zorder=3)
        lo, hi = sorted((r["open"], r["close"]))
        ax.add_patch(Rectangle((i - 0.36, lo), 0.72, max(hi - lo, (r["high"] - r["low"]) * 0.03 + 1e-12), color=col, zorder=3))
    short = s.direction == "SHORT"
    ax.add_patch(Rectangle((0, s.zone[0]), right, s.zone[1] - s.zone[0], color="#f23645" if short else "#2962ff", alpha=0.15, zorder=1))
    ax.text(1, s.zone[1] if short else s.zone[0], "SUPPLY ZONE (4H)" if short else "DEMAND ZONE (4H)", fontsize=9,
            va="bottom" if short else "top", fontweight="bold", color="#f23645" if short else "#2962ff")
    ax.add_patch(Rectangle((0, min(s.fvg)), right, abs(s.fvg[1] - s.fvg[0]), color="#9e9e9e", alpha=0.25, zorder=1))
    ax.text(1, sum(s.fvg) / 2, "FVG", fontsize=9, va="center", color="#555555", fontweight="bold")
    ax.hlines(s.entry, n - 10, right, color="#131722", lw=1.5, zorder=4)
    ax.text(right, s.entry, " ENTRY", va="center", fontsize=8.5, fontweight="bold")
    ax.hlines(s.stop_level, n - 10, right, color="#f23645", lw=1.5, ls="--", zorder=4)
    ax.text(right, s.stop_level, " STOP (2h close)", va="center", fontsize=8.5, color="#f23645", fontweight="bold")
    for k, tp in enumerate(s.tps, 1):
        ax.hlines(tp, n - 10, right, color="#089981", lw=1.0, ls=(0, (5, 3)), zorder=4)
        ax.text(right, tp, f" TP{k}", va="center", fontsize=8.5, color="#089981", fontweight="bold")
    ax.axhline(s.sweep, color="#ff9800", lw=0.8, ls=":")
    ax.text(1, s.sweep, "$$$ swept", fontsize=8.5, color="#ff9800", va="bottom")
    ax.set_xlim(-1, right + 8)
    ticks = list(range(0, n, 18))
    ax.set_xticks(ticks, [df["ts"].iat[i].tz_convert("Asia/Dhaka").strftime("%d %b\n%H:%M") for i in ticks])
    ax.yaxis.tick_right()
    ax.grid(color="#eeeeee", lw=0.8)
    ax.set_title(f"{coin(symbol)} · 2H · PLAYBOOK {s.direction}  (Bangladesh time)", fontsize=12, fontweight="bold")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return path


def summary(title: str, rows) -> str:
    """Playbook-only performance report."""
    rows = list(rows)
    closed = [r for r in rows if r["status"] == "closed"]
    cancelled = [r for r in rows if r["status"] == "cancelled"]
    open_ = [r for r in rows if r["status"] in ("pending", "active")]
    lines = [title, LABEL, "",
             f"Signals: {len(rows)}  |  closed trades: {len(closed)}  |  cancelled/expired: {len(cancelled)}  |  open: {len(open_)}"]
    if closed:
        rs = [r["result_r"] for r in closed]
        wins, losses = [x for x in rs if x > 0], [-x for x in rs if x < 0]
        pf = sum(wins) / sum(losses) if losses else float("inf")
        lines.append(f"Expectancy: {sum(rs) / len(rs):+.2f}R per trade  |  total {sum(rs):+.2f}R  |  "
                     f"profit factor {pf:.2f}  |  win rate {len(wins) / len(rs):.0%}")
        for k in (1, 2, 3, 4):
            lines.append(f"TP{k} hit rate: {sum(r['tp_hits'] >= k for r in closed) / len(closed):.0%}")
        for side in ("LONG", "SHORT"):
            sr = [r["result_r"] for r in closed if r["direction"] == side]
            if sr:
                lines.append(f"{side}: {len(sr)} trades, {sum(sr) / len(sr):+.2f}R avg")
        if len(closed) < 30:
            lines.append(f"\nOnly {len(closed)} closed trades: far too few to judge. Need 30+, ideally 100.")
    for r in rows[-10:]:
        res = f"{r['result_r']:+.2f}R" if r["result_r"] is not None else r["status"]
        lines.append(f"• {coin(r['symbol'])} {r['direction']} {dhaka(parse(r['created_at']))}: {res}")
    return "\n".join(lines)
