"""SuperTrend-flip (ST) strategy: WATCH ONLY. It did not pass testing (walk-forward 2026-12-21: unseen 2024-2025
+0.05R per trade, PF 1.10, p 0.24), so it is tracked live to see whether the small edge holds.

Rules (the setting chosen on 2020-2023 in D:\\crypto-ict-test\\walkforward, unchanged):
- On each closed 4h candle: SuperTrend(7, 4) flips up, close > EMA 200, MACD(12,26,9) histogram > 0 and rising
  -> LONG. Mirror for SHORT. One trade per coin at a time.
- Entry at market: the open of the first 1m candle after the 4h close, plus 0.05% slippage.
- Stop = entry -/+ 3 x ATR(14) of the signal candle; after every later 4h close it is reset to entry -/+ 3 x that
  candle's ATR (it can move either way). Checked on 1m candles, stop first.
- Exit on the stop or on an opposite SuperTrend flip at a 4h close (at the next 1m open). No target, no time limit.
- Result in R = move / initial stop distance, minus 0.14% round-trip costs. Funding is not counted live.
- At most MAX_SAME_SIDE open ST signals in one direction are sent; the rest are tracked silently as ST-SHADOW.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from signalbot.ict.monitor import Event
from signalbot.ict.sessions import dhaka
from signalbot.ict.setup import ROUND_TRIP_COST
from signalbot.ict.store import iso, parse

STRATEGY, SHADOW = "ST", "ST-SHADOW"
PERIOD, MULT, EMA_LEN, SL_MULT = 7, 4.0, 200, 3.0
SLIP = 0.0005
COINS = 20
MAX_SAME_SIDE = 3
BARS = 1000                     # 4h candles fetched (long, so EMA 200 and the bands settle)
BAR = timedelta(hours=4)
ENTRY_LATE = timedelta(minutes=30)  # no new entry if the 4h data comes later than this after the close
LABEL = "📈 SUPERTREND — WATCH ONLY. Did not pass testing. Do not trade."


# ---------------- indicators (same maths as the backtest, wf.py) ----------------
def wilder(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).ewm(alpha=1 / n, adjust=False, min_periods=n, ignore_na=True).mean().to_numpy()


def ema(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def true_range(h: np.ndarray, l: np.ndarray, c: np.ndarray) -> np.ndarray:
    pc = np.r_[np.nan, c[:-1]]
    return np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))


def direction(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = PERIOD, mult: float = MULT) -> np.ndarray:
    """Pine ta.supertrend direction: -1 = uptrend, +1 = downtrend (NaN before the ATR exists)."""
    a = wilder(true_range(h, l, c), period)
    src = (h + l) / 2
    out = np.full(len(c), np.nan)
    lower = upper = st_prev = np.nan
    for i in range(len(c)):
        if not np.isfinite(a[i]):
            continue
        lo_b, up_b = src[i] - mult * a[i], src[i] + mult * a[i]
        if i > 0 and np.isfinite(lower):
            lo_b = lo_b if (lo_b > lower or c[i - 1] < lower) else lower
            up_b = up_b if (up_b < upper or c[i - 1] > upper) else upper
        if not np.isfinite(st_prev):
            di = 1
        elif st_prev == upper:
            di = -1 if c[i] > up_b else 1
        else:
            di = 1 if c[i] < lo_b else -1
        lower, upper = lo_b, up_b
        st_prev = lo_b if di == -1 else up_b
        out[i] = di
    return out


def indicators(f4: pd.DataFrame) -> pd.DataFrame:
    """Per closed 4h candle: signal (+1/-1/0), up/down flips, ATR(14), close time."""
    h, l, c = (f4[x].to_numpy(float) for x in ("high", "low", "close"))
    di = direction(h, l, c)
    pdi = np.r_[np.nan, di[:-1]]
    m = ema(c, 12) - ema(c, 26)
    hist = m - ema(m, 9)
    ph = np.r_[np.nan, hist[:-1]]
    e = ema(c, EMA_LEN)
    up, dn = (di == -1) & (pdi == 1), (di == 1) & (pdi == -1)
    ready = np.arange(len(c)) >= EMA_LEN
    with np.errstate(invalid="ignore"):
        sig = np.where(ready & up & (c > e) & (hist > 0) & (hist > ph), 1,
                       np.where(ready & dn & (c < e) & (hist < 0) & (hist < ph), -1, 0))
    return pd.DataFrame({"close_ts": f4["ts"] + BAR, "close": c, "sig": sig, "up": up, "dn": dn,
                         "atr": wilder(true_range(h, l, c), 14)})


# ---------------- 4h decisions for open trades ----------------
def decisions(row: sqlite3.Row | dict, ind: pd.DataFrame) -> list[list]:
    """New [close time, flip?, new stop] entries for 4h closes after the trade's last decided close."""
    d = 1 if row["direction"] == "LONG" else -1
    det = json.loads(row["details"]) if isinstance(row["details"], str) else row["details"]
    done = pd.Timestamp(det["decided_to"])
    out = []
    for r in ind[ind["close_ts"] > done].itertuples():
        flip = bool(r.dn if d == 1 else r.up)
        stop = row["entry"] - d * SL_MULT * r.atr if np.isfinite(r.atr) else None
        out.append([iso(r.close_ts.to_pydatetime()), flip, stop])
    return out


# ---------------- tracking on 1m candles ----------------
def step(row: sqlite3.Row | dict, candles: pd.DataFrame) -> tuple[dict, list[Event]]:
    """Advance one ST trade over new closed 1m candles. Stops at a 4h close whose decision is not known yet."""
    s = dict(row)
    d = 1 if s["direction"] == "LONG" else -1
    det = json.loads(s["details"])
    entry, risk = s["entry"], abs(s["entry"] - s["stop"])
    cost_r = entry * ROUND_TRIP_COST / risk
    bars = det.get("bars", [])
    nxt = parse(det["applied_to"]) + BAR
    events: list[Event] = []
    checked = parse(s["checked_to"])

    def close(t: datetime, px: float, reason: str, text: str) -> None:
        r = d * (px - entry) / risk - cost_r
        s.update(status="closed", closed_at=iso(t), result_r=r, remaining=0.0, close_reason=reason)
        det["exit"] = px
        events.append(Event(text, f"Exit {px:.6g}. Result for the tracked plan: {r:+.2f}R after costs.", t))

    for c in candles.itertuples():
        t = c.ts.to_pydatetime()
        if t >= nxt:  # a 4h close has passed: apply its decision first
            dec = next((b for b in bars if parse(b[0]) == nxt), None)
            if dec is None:
                break  # the 4h decision isn't known yet: wait at this candle
            det["applied_to"] = dec[0]
            nxt += BAR
            if dec[1]:
                close(t, c.open, "SuperTrend flipped", "🔄 SuperTrend flipped against the trade — tracked plan exits.")
                checked = t + timedelta(minutes=1)
                break
            if dec[2] is not None:
                s["stop_now"] = dec[2]
        stop = s["stop_now"]
        if (c.low - stop) * d <= 0 if d == 1 else (c.high - stop) * d <= 0:
            px = min(c.open, stop) if d == 1 else max(c.open, stop)
            close(t, px, "stop", "🛑 Stop hit.")
            checked = t + timedelta(minutes=1)
            break
        checked = t + timedelta(minutes=1)
    s["checked_to"] = iso(checked)
    s["details"] = json.dumps(det, default=str)
    keys = row.keys() if hasattr(row, "keys") else row
    changed = {k: v for k, v in s.items() if k in keys and row[k] != v}
    return changed, events


# ---------------- signals ----------------
def new_signal(symbol: str, side: int, bar_close: datetime, open_px: float, atr: float, strategy: str,
               source: str, btc_text: str, now: datetime) -> dict:
    entry = open_px * (1 + SLIP * side)
    stop = entry - side * SL_MULT * atr
    direction_ = "LONG" if side == 1 else "SHORT"
    return {
        "setup_key": setup_key(symbol, direction_, bar_close), "symbol": symbol, "direction": direction_,
        "created_at": iso(now), "data_ts": iso(bar_close - BAR), "source": source, "strategy": strategy,
        "entry_low": entry, "entry_high": entry, "entry": entry, "stop": stop, "targets": [],
        "status": "active", "valid_until": iso(bar_close), "filled_at": iso(bar_close), "stop_now": stop,
        "remaining": 1.0, "realised_r": 0.0, "checked_to": iso(bar_close),
        "details": {"decided_to": iso(bar_close), "applied_to": iso(bar_close), "bars": [], "atr": atr,
                    "open_px": open_px, "btc": btc_text},
    }


def setup_key(symbol: str, direction_: str, bar_close: datetime) -> str:
    return f"ST|{symbol}|{direction_}|{iso(bar_close)}"


# ---------------- messages ----------------
def coin(symbol: str) -> str:
    return symbol.split(":")[0]


def signal_text(row: dict, now: datetime) -> tuple[str, str]:
    arrow = "🟢 LONG" if row["direction"] == "LONG" else "🔴 SHORT"
    risk = abs(row["entry"] - row["stop"])
    caption = (f"📈 SUPERTREND {arrow} {coin(row['symbol'])}\n"
               f"Entry (market, 4h close {dhaka(parse(row['filled_at']))}): {row['entry']:.6g}\n"
               f"Stop: {row['stop']:.6g} ({risk / row['entry']:.1%} away)\n"
               f"Exit: the stop, or when SuperTrend flips the other way at a 4h close. No target.\n"
               f"The stop is updated after every 4h close (you get one message listing them).\n\n{LABEL}")
    detail = (f"Why: SuperTrend({PERIOD}, {MULT:g}) flipped {'up' if row['direction'] == 'LONG' else 'down'} on the "
              f"4h close, price {'above' if row['direction'] == 'LONG' else 'below'} EMA {EMA_LEN}, MACD histogram "
              f"{'positive and rising' if row['direction'] == 'LONG' else 'negative and falling'}.\n"
              f"Stop = entry ∓ {SL_MULT:g} × ATR(14) of the latest 4h candle.\n"
              f"BTC: {row['details'].get('btc', 'n/a')}\n"
              f"Backtest (unseen 2024-2025): about 1 win in 3, +0.05R per trade, long losing runs. "
              f"Tracked results include 0.14% costs, not funding.\n{LABEL}")
    return caption, detail


def stops_text(items: list[tuple[str, str, float]], bar_close: datetime) -> str:
    lines = [f"📈 SuperTrend stops after the {dhaka(bar_close)} 4h close", LABEL, ""]
    lines += [f"• {coin(sym)} {side}: stop {px:.6g}" for sym, side, px in items]
    return "\n".join(lines)


def update_text(symbol: str, direction_: str, what: str, extra: str = "") -> str:
    return f"📈 SUPERTREND {coin(symbol)} {direction_}: {what}\n{extra}".rstrip()


def _stats(rows) -> str:
    rs = [r["result_r"] for r in rows]
    if not rs:
        return "no closed trades yet"
    wins, losses = [x for x in rs if x > 0], [-x for x in rs if x < 0]
    pf = sum(wins) / sum(losses) if losses else float("inf")
    return (f"{len(rs)} closed, {sum(rs) / len(rs):+.2f}R per trade, total {sum(rs):+.2f}R, "
            f"PF {pf:.2f}, win rate {len(wins) / len(rs):.0%}")


def summary(title: str, sent, shadow) -> str:
    """ST-only report: the sent signals, plus all trades including the silent ones over the cap."""
    sent, shadow = list(sent), list(shadow)
    closed = [r for r in sent if r["status"] == "closed"]
    both = closed + [r for r in shadow if r["status"] == "closed"]
    open_ = [r for r in sent if r["status"] == "active"]
    lines = [title, LABEL, "", f"Sent signals: {len(sent)}  |  open: {len(open_)}",
             f"Sent: {_stats(closed)}", f"All incl. over-the-cap (what the test measured): {_stats(both)}"]
    for side in ("LONG", "SHORT"):
        sr = [r["result_r"] for r in both if r["direction"] == side]
        if sr:
            lines.append(f"{side}: {len(sr)} trades, {sum(sr) / len(sr):+.2f}R avg")
    if len(both) < 100:
        lines.append(f"\nJudged after 100 closed trades (now {len(both)}) or on 2027-06-30.")
    for r in sent[-10:]:
        res = f"{r['result_r']:+.2f}R" if r["result_r"] is not None else "open"
        lines.append(f"• {coin(r['symbol'])} {r['direction']} {dhaka(parse(r['created_at']))}: {res}")
    return "\n".join(lines)
