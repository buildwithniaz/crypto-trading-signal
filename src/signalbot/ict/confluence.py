"""Extra confirmations from the 120-strategy master prompt that can be computed from free Binance data.

INFORMATION ONLY: they are computed after a signal has already been chosen by its own rules (ICT or playbook) and
never decide whether a signal is sent, nor its levels. They are shown in a reply under the signal and saved with it,
so that after enough closed trades we can check which of them actually came before winners.

Each item reads 'bull', 'bear' or 'neutral'. Items are grouped (trend, momentum, candles, volume and order flow,
derivatives, lower timeframes) and a group agrees only when most of its items agree, so that several indicators
saying the same thing are not counted as independent confirmations.
Only closed candles are used.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from signalbot.ict import structure as st

BULL, BEAR, NEUTRAL = "bull", "bear", "neutral"


@dataclass
class Item:
    group: str
    name: str
    view: str  # bull / bear / neutral
    note: str


@dataclass
class Inputs:
    """Closed-candle frames (ts, open, high, low, close, volume), any may be missing."""

    trigger: pd.DataFrame                   # the signal's own timeframe (1H for ICT, 2H for playbook)
    h1: pd.DataFrame | None = None
    h4: pd.DataFrame | None = None
    d1_long: pd.DataFrame | None = None     # long daily history, for weekly and monthly structure
    m15: pd.DataFrame | None = None
    m5: pd.DataFrame | None = None
    taker: pd.DataFrame | None = None       # 1H candles with taker_buy (base volume bought by takers)
    funding: float | None = None
    oi_change_4h: float | None = None
    notes: list[str] = field(default_factory=list)


# ---------------- indicators ----------------
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def macd_hist(c: pd.Series) -> pd.Series:
    line = ema(c, 12) - ema(c, 26)
    return line - line.ewm(span=9, adjust=False, min_periods=9).mean()


def stoch_rsi(c: pd.Series) -> tuple[pd.Series, pd.Series]:
    r = rsi(c)
    lo, hi = r.rolling(14).min(), r.rolling(14).max()
    k = ((r - lo) / (hi - lo).replace(0, np.nan) * 100).rolling(3).mean()
    return k, k.rolling(3).mean()


def adx(df: pd.DataFrame, n: int = 14) -> tuple[float, float, float]:
    h, lo, c = df["high"], df["low"], df["close"]
    up, dn = h.diff(), -lo.diff()
    plus = np.where((up > dn) & (up > 0), up, 0.0)
    minus = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = st.atr(df, n) * n  # smoothed true range sum
    a = 1 / n
    pdi = 100 * pd.Series(plus, index=df.index).ewm(alpha=a, adjust=False).mean() * n / tr
    mdi = 100 * pd.Series(minus, index=df.index).ewm(alpha=a, adjust=False).mean() * n / tr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return float(dx.ewm(alpha=a, adjust=False).mean().iat[-1]), float(pdi.iat[-1]), float(mdi.iat[-1])


def resample(d1: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Weekly ('W-SUN' weeks starting Monday) or monthly ('MS') candles from daily ones; the forming one dropped."""
    g = d1.set_index("ts").resample(rule, label="left", closed="left")
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum(), "n": g["close"].count()}).dropna()
    out = out.iloc[:-1]  # the last period is still forming
    return out.reset_index().drop(columns="n")


def volume_profile(df: pd.DataFrame, bins: int = 50) -> tuple[float, float, float]:
    """(POC, VAL, VAH): each candle's volume spread evenly over its range; value area = 70% around the POC."""
    lo, hi = float(df["low"].min()), float(df["high"].max())
    if hi <= lo:
        return lo, lo, hi
    edges = np.linspace(lo, hi, bins + 1)
    vol = np.zeros(bins)
    for h, low, v in zip(df["high"], df["low"], df["volume"], strict=True):
        a, b = np.searchsorted(edges, low, side="right") - 1, np.searchsorted(edges, h, side="left")
        a, b = max(a, 0), min(max(b, a + 1), bins)
        vol[a:b] += v / (b - a)
    poc = int(vol.argmax())
    i = j = poc
    total, need = vol[poc], 0.7 * vol.sum()
    while total < need and (i > 0 or j < bins - 1):
        left = vol[i - 1] if i > 0 else -1
        right = vol[j + 1] if j < bins - 1 else -1
        if right >= left:
            j += 1
            total += vol[j]
        else:
            i -= 1
            total += vol[i]
    mid = (edges[:-1] + edges[1:]) / 2
    return float(mid[poc]), float(edges[i]), float(edges[j + 1])


def candle_patterns(df: pd.DataFrame) -> list[tuple[str, str]]:
    """Patterns completed by the last closed candle: (name, bull/bear/neutral)."""
    if len(df) < 20:
        return []
    o, h, lo, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = float(st.atr(df).iat[-1])
    body, rng = abs(c - o), h - lo
    upper, lower = h - np.maximum(o, c), np.minimum(o, c) - lo
    green, red = c > o, c < o
    out = []
    r = rng[-1] if rng[-1] > 0 else 1e-12
    if green[-1] and red[-2] and c[-1] >= o[-2] and o[-1] <= c[-2] and body[-1] > body[-2]:
        out.append(("bullish engulfing", BULL))
    if red[-1] and green[-2] and c[-1] <= o[-2] and o[-1] >= c[-2] and body[-1] > body[-2]:
        out.append(("bearish engulfing", BEAR))
    if lower[-1] >= 2 * body[-1] and lower[-1] >= 0.6 * r and upper[-1] <= 0.25 * r:
        out.append(("hammer / bullish pin bar", BULL))
    if upper[-1] >= 2 * body[-1] and upper[-1] >= 0.6 * r and lower[-1] <= 0.25 * r:
        # after a rise it is a shooting star; after a fall an inverted hammer
        rising = c[-2] > c[-6]
        out.append(("shooting star / bearish pin bar", BEAR) if rising else ("inverted hammer", BULL))
    if body[-1] <= 0.1 * r and rng[-1] > 0.3 * a:
        out.append(("doji (indecision)", NEUTRAL))
    small_mid = body[-2] <= 0.35 * max(body[-3], 1e-12)
    if red[-3] and body[-3] >= 0.6 * a and small_mid and green[-1] and c[-1] > (o[-3] + c[-3]) / 2:
        out.append(("morning star", BULL))
    if green[-3] and body[-3] >= 0.6 * a and small_mid and red[-1] and c[-1] < (o[-3] + c[-3]) / 2:
        out.append(("evening star", BEAR))
    if h[-1] < h[-2] and lo[-1] > lo[-2]:
        out.append(("inside bar", NEUTRAL))
    if red[-2] and green[-1] and abs(lo[-1] - lo[-2]) <= 0.1 * a:
        out.append(("tweezer bottom", BULL))
    if green[-2] and red[-1] and abs(h[-1] - h[-2]) <= 0.1 * a:
        out.append(("tweezer top", BEAR))
    if red[-3] and red[-2] and green[-1] and c[-1] > o[-2]:
        out.append(("three-candle reversal up", BULL))
    if green[-3] and green[-2] and red[-1] and c[-1] < o[-2]:
        out.append(("three-candle reversal down", BEAR))
    if body[-1] >= 0.7 * r and rng[-1] >= a:
        out.append(("strong body candle", BULL if green[-1] else BEAR))
    return out


def rsi_divergence(df: pd.DataFrame) -> str:
    """Regular divergence between the last two confirmed swing lows (bull) or highs (bear) in the last 60 candles."""
    if len(df) < 60:
        return NEUTRAL
    r = rsi(df["close"]).to_numpy()
    sw = [s for s in st.swings(df, 2) if s.idx >= len(df) - 60 and s.confirmed_at < len(df)]
    lows = [s for s in sw if s.kind == "low"][-2:]
    highs = [s for s in sw if s.kind == "high"][-2:]
    bull = len(lows) == 2 and lows[1].price < lows[0].price and r[lows[1].idx] > r[lows[0].idx]
    bear = len(highs) == 2 and highs[1].price > highs[0].price and r[highs[1].idx] < r[highs[0].idx]
    if bull and not bear:
        return BULL
    if bear and not bull:
        return BEAR
    return NEUTRAL


def _trend(df: pd.DataFrame | None) -> str:
    if df is None or len(df) < 20:
        return NEUTRAL
    t, _ = st.structure(df, 2)
    return {"bull": BULL, "bear": BEAR}.get(t, NEUTRAL)


def _side(x: float, level: float) -> str:
    if not (np.isfinite(x) and np.isfinite(level)):
        return NEUTRAL
    return BULL if x > level else BEAR if x < level else NEUTRAL


def _p(x: float) -> str:
    return f"{x:.6g}"


# ---------------- the checks ----------------
def compute(inp: Inputs, direction: str, entry: float) -> list[Item]:
    items: list[Item] = []
    add = items.append
    f = inp.trigger
    c = f["close"]
    price = float(c.iat[-1])
    words = {BULL: "bullish", BEAR: "bearish", NEUTRAL: "unclear"}

    # trend
    for label, df in (("1H", inp.h1), ("4H", inp.h4)):
        if df is not None and len(df) >= 200:
            e = float(ema(df["close"], 200).iat[-1])
            add(Item("trend", f"EMA 200 ({label})", _side(price, e), f"price {'above' if price > e else 'below'} {_p(e)}"))
    if inp.h4 is not None and len(inp.h4) >= 60:
        e20, e50 = ema(inp.h4["close"], 20).iat[-1], ema(inp.h4["close"], 50).iat[-1]
        add(Item("trend", "EMA 20/50 (4H)", _side(e20, e50), f"EMA 20 {'above' if e20 > e50 else 'below'} EMA 50"))
    if inp.h4 is not None and len(inp.h4) >= 80:
        h4 = inp.h4
        conv = (h4["high"].rolling(9).max() + h4["low"].rolling(9).min()) / 2
        base = (h4["high"].rolling(26).max() + h4["low"].rolling(26).min()) / 2
        span_a = ((conv + base) / 2).shift(26)
        span_b = ((h4["high"].rolling(52).max() + h4["low"].rolling(52).min()) / 2).shift(26)
        top, bot = max(span_a.iat[-1], span_b.iat[-1]), min(span_a.iat[-1], span_b.iat[-1])
        view = BULL if price > top else BEAR if price < bot else NEUTRAL
        add(Item("trend", "Ichimoku cloud (4H)", view, "price " + {BULL: "above", BEAR: "below", NEUTRAL: "inside"}[view] + " the cloud"))
    if inp.h4 is not None and len(inp.h4) >= 60:
        val, pdi, mdi = adx(inp.h4)
        view = (BULL if pdi > mdi else BEAR) if val >= 25 else NEUTRAL
        add(Item("trend", "ADX (4H)", view, f"{val:.0f} ({'trending' if val >= 25 else 'weak trend'}, "
                 f"{'+DI' if pdi > mdi else '-DI'} leads)"))
    if inp.d1_long is not None and len(inp.d1_long) >= 120:
        wk = _trend(resample(inp.d1_long, "W-SUN"))
        add(Item("trend", "Weekly structure", wk, words[wk]))
        mo = resample(inp.d1_long, "MS")
        mv = _trend(mo) if len(mo) >= 20 else NEUTRAL
        add(Item("trend", "Monthly structure", mv, words[mv] + ("" if len(mo) >= 20 else " (not enough history)")))

    # momentum (on the signal's timeframe)
    if len(f) >= 60:
        rv = float(rsi(c).iat[-1])
        view = BULL if rv < 30 else BEAR if rv > 70 else NEUTRAL
        add(Item("momentum", "RSI 14", view, f"{rv:.0f}" + (" oversold" if rv < 30 else " overbought" if rv > 70 else "")))
        dv = rsi_divergence(f)
        add(Item("momentum", "RSI divergence", dv, {BULL: "bullish divergence", BEAR: "bearish divergence", NEUTRAL: "none"}[dv]))
        hist = macd_hist(c)
        cross = "crossed up" if hist.iat[-1] > 0 >= hist.iloc[-4:-1].min() else "crossed down" if hist.iat[-1] < 0 <= hist.iloc[-4:-1].max() else ""
        add(Item("momentum", "MACD", _side(float(hist.iat[-1]), 0.0), f"histogram {'positive' if hist.iat[-1] > 0 else 'negative'}" + (f", {cross} recently" if cross else "")))
        k, d = stoch_rsi(c)
        kv, dv2 = float(k.iat[-1]), float(d.iat[-1])
        view = BULL if kv < 20 and kv > dv2 else BEAR if kv > 80 and kv < dv2 else NEUTRAL
        add(Item("momentum", "Stochastic RSI", view, f"K {kv:.0f} / D {dv2:.0f}"))
        for n1, n2 in ((9, 21),):
            a1, a2 = ema(c, n1).iat[-1], ema(c, n2).iat[-1]
            add(Item("momentum", f"EMA {n1}/{n2}", _side(a1, a2), f"EMA {n1} {'above' if a1 > a2 else 'below'} EMA {n2}"))

    # candles
    pats = [(f"{p} (signal TF)", v) for p, v in candle_patterns(f)]
    if inp.m15 is not None:
        pats += [(f"{p} (15M)", v) for p, v in candle_patterns(inp.m15)]
    for name, v in pats:
        add(Item("candles", name, v, "last closed candle"))
    if not pats:
        add(Item("candles", "Candle pattern", NEUTRAL, "none on the last closed candles"))

    # volume and order flow
    if len(f) >= 40:
        mid, sd = c.rolling(20).mean(), c.rolling(20).std()
        width = (4 * sd / mid)
        squeeze = width.iat[-1] <= width.iloc[-120:].quantile(0.2)
        pos = (price - (mid.iat[-1] - 2 * sd.iat[-1])) / (4 * sd.iat[-1]) if sd.iat[-1] > 0 else 0.5
        view = BULL if pos < 0.1 else BEAR if pos > 0.9 else NEUTRAL
        add(Item("volatility", "Bollinger Bands", view, f"price at {pos:.0%} of the band" + (" · SQUEEZE (move likely)" if squeeze else "")))
        atr_pct = st.atr(f)
        rank = float((atr_pct.iloc[-120:] <= atr_pct.iat[-1]).mean())
        add(Item("volatility", "ATR", NEUTRAL, f"volatility in the {'top' if rank > 0.8 else 'bottom' if rank < 0.2 else 'middle'} part of its 120-candle range ({rank:.0%})"))
    src = inp.m15 if inp.m15 is not None and len(inp.m15) >= 8 else inp.h1
    if src is not None and len(src) >= 8:
        day0 = src["ts"].iat[-1].normalize()
        today = src[src["ts"] >= day0]
        if len(today) < 4:
            today = src.iloc[-24:]
        tp = (today["high"] + today["low"] + today["close"]) / 3
        vw = float((tp * today["volume"]).sum() / today["volume"].sum()) if today["volume"].sum() > 0 else float("nan")
        add(Item("flow", "VWAP (today, UTC)", _side(price, vw), f"price {'above' if price > vw else 'below'} {_p(vw)}"))
    if inp.h1 is not None and len(inp.h1) >= 168:
        poc, val, vah = volume_profile(inp.h1.iloc[-168:])
        long_ = direction == "LONG"
        good = entry <= poc if long_ else entry >= poc
        where = "below VAL" if entry < val else "above VAH" if entry > vah else "inside the value area"
        add(Item("flow", "Volume profile (7d)", (BULL if long_ else BEAR) if good else (BEAR if long_ else BULL),
                 f"entry {where}; POC {_p(poc)}, VAL {_p(val)}, VAH {_p(vah)}"))
    if inp.taker is not None and len(inp.taker) >= 24:
        t = inp.taker.iloc[-24:]
        delta = 2 * t["taker_buy"] - t["volume"]
        cvd = float(delta.sum() / t["volume"].sum()) if t["volume"].sum() > 0 else 0.0
        move = float(t["close"].iat[-1] / t["open"].iat[0] - 1)
        div = (move < 0 < cvd) or (move > 0 > cvd)
        view = BULL if cvd > 0.02 else BEAR if cvd < -0.02 else NEUTRAL
        add(Item("flow", "CVD (taker buy − sell, 24h)", view, f"{cvd:+.1%} of volume" + (
            f" · DELTA DIVERGENCE (price {move:+.1%})" if div else "")))

    # derivatives
    if inp.funding is not None:
        fv = inp.funding
        view = BEAR if fv >= 0.0005 else BULL if fv <= -0.0005 else NEUTRAL  # crowded side tends to get squeezed
        add(Item("derivatives", "Funding", view, f"{fv:+.4%} per 8h" + (" (longs crowded)" if fv >= 0.0005 else " (shorts crowded)" if fv <= -0.0005 else "")))
    if inp.oi_change_4h is not None and len(f) >= 5:
        move = float(c.iat[-1] / c.iat[-3] - 1) if len(f) >= 3 else 0.0
        oi = inp.oi_change_4h
        if oi < -0.03 and move > 0:
            view, note = BULL, "price up, OI falling fast: short squeeze"
        elif oi < -0.03 and move < 0:
            view, note = BEAR, "price down, OI falling fast: long squeeze"
        elif oi > 0.03:
            view, note = (BULL if move > 0 else BEAR), f"OI rising with price {'up' if move > 0 else 'down'}: new positions"
        else:
            view, note = NEUTRAL, "no big OI change"
        add(Item("derivatives", "Open interest / squeeze", view, f"OI {oi:+.1%} in 4h, {note}"))

    # lower timeframes
    for label, df in (("15M", inp.m15), ("5M", inp.m5)):
        if df is not None:
            v = _trend(df)
            add(Item("lower TF", f"{label} structure", v, words[v]))
    return items


GROUPS = ("trend", "momentum", "candles", "flow", "derivatives", "lower TF", "volatility")


def verdicts(items: list[Item], direction: str) -> dict[str, str]:
    """Per group: 'agrees', 'against' or 'mixed/none' for this direction."""
    want = BULL if direction == "LONG" else BEAR
    out = {}
    for g in GROUPS:
        views = [i.view for i in items if i.group == g and i.view != NEUTRAL]
        if g == "volatility" or not views:
            continue
        pro = sum(v == want for v in views)
        con = len(views) - pro
        out[g] = "agrees" if pro > con else "against" if con > pro else "mixed"
    return out


def text(items: list[Item], direction: str, coin: str) -> str:
    want = BULL if direction == "LONG" else BEAR
    mark = {True: "✅", False: "❌"}
    v = verdicts(items, direction)
    lines = [f"➕ {coin} {direction} — extra confirmations (INFO ONLY: they did not choose this signal)", ""]
    for g in GROUPS:
        rows = [i for i in items if i.group == g]
        if not rows:
            continue
        lines.append(f"{g.upper()}" + (f" — {v[g]}" if g in v else ""))
        for i in rows:
            sym = "▫️" if i.view == NEUTRAL else mark[i.view == want]
            lines.append(f"{sym} {i.name}: {i.note}")
        lines.append("")
    agree = sum(x == "agrees" for x in v.values())
    against = sum(x == "against" for x in v.values())
    lines.append(f"Groups agreeing: {agree} · against: {against} · mixed: {len(v) - agree - against}")
    lines.append("Not checked (data not available free): liquidation heatmap, footprint / bid-ask order flow. "
                 "Not coded (judgement calls): trendlines, IFVG, breaker and mitigation blocks, news setups. "
                 "None of these extras has been tested for an edge.")
    return "\n".join(lines)[:4000]


def summary(items: list[Item], direction: str) -> dict:
    """What gets saved with the signal, for later analysis."""
    return {"groups": verdicts(items, direction),
            "items": [[i.group, i.name, i.view, i.note] for i in items]}
