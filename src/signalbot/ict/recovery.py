"""Recovery report after an interruption: the analyst was off, or its scans had no market data.

What it can say honestly:
- when the last good scan ran and when scanning works again (known times),
- what the tracked signals did meanwhile (the monitor replays the missed 1m candles),
- how far BTC, ETH and the biggest movers went (from trigger candles: 1H covers about 12 days).
Setups that may have formed during the gap are never sent late: their entries are stale.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from signalbot.ict.messages import coin
from signalbot.ict.sessions import dhaka
from signalbot.ict.store import parse

SCAN_EVERY = timedelta(hours=1)
GAP = timedelta(minutes=95)  # at least one missed hourly scan
LATE = timedelta(minutes=5)  # a monitor event older than this is a past event, not live news


def read_time(path: Path) -> datetime | None:
    try:
        return parse(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def duration(d: timedelta) -> str:
    minutes = int(d.total_seconds() // 60)
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    parts = ([f"{days}d"] if days else []) + ([f"{hours}h"] if hours or days else []) + [f"{mins}m"]
    return " ".join(parts)


def late_note(at: datetime | None, now: datetime) -> str:
    """Prefix for a signal update that happened during a gap."""
    if at is None or now - at <= LATE:
        return ""
    return f"⏪ PAST EVENT at {dhaka(at)}, while the analyst was offline. Not a new signal.\n"


def _change(frame: pd.DataFrame, since: datetime) -> float | None:
    """Close of the last candle that had closed by `since` → latest close."""
    closed = frame[frame["ts"] + (frame["ts"].iat[-1] - frame["ts"].iat[-2]) <= pd.Timestamp(since)]
    if closed.empty or len(closed) == len(frame):
        return None
    return float(frame["close"].iat[-1] / closed["close"].iat[-1] - 1)


def _floor(t: datetime, step: timedelta) -> datetime:
    return t - (t - t.replace(hour=0, minute=0, second=0, microsecond=0)) % step


def _signal_line(r: sqlite3.Row, start: datetime) -> str | None:
    strategy = r["strategy"] if "strategy" in r.keys() else "ICT"
    if strategy == "ST-SHADOW":
        return None  # silent SuperTrend trades over the cap: never in messages
    tag = {"PB": "[Playbook] ", "ST": "[SuperTrend] "}.get(strategy, "")
    name = f"{tag}{coin(r['symbol'])} {r['direction']}"
    closed = r["closed_at"] and parse(r["closed_at"]) >= start
    if closed and r["status"] == "closed":
        return f"• {name}: {r['close_reason']} at {dhaka(parse(r['closed_at']))} ({r['result_r']:+.2f}R)"
    if closed and r["status"] == "cancelled":
        return f"• {name}: {r['close_reason']} at {dhaka(parse(r['closed_at']))}"
    if r["status"] == "pending":
        return f"• {name}: still waiting for entry until {dhaka(parse(r['valid_until']))}"
    if r["status"] == "active":
        hits = f", {r['tp_hits']} target(s) hit" if r["tp_hits"] else ""
        return f"• {name}: in the trade{hits}, stop now {r['stop_now']:.6g}"
    return None


def report(start: datetime, now: datetime, *, alive_until: datetime | None, at_startup: bool,
           signals: list[sqlite3.Row], frames: dict[str, pd.DataFrame], btc_text: str, scanned: int,
           skipped: int) -> str:
    # scan times strictly between the last good scan and this one
    step = SCAN_EVERY
    missed = max(0, round((_floor(now, step) - _floor(start, step)) / step) - 1)
    signals = [r for r in signals if parse(r["created_at"]) < now]  # not the ones this scan just sent
    lines = ["🛠 SYSTEM RECOVERY REPORT", ""]
    lines.append(f"Last good scan: {dhaka(start)}")
    if at_startup:
        if alive_until and alive_until - start > GAP:
            lines.append(f"Scans had no market data until {dhaka(alive_until)} (internet or Binance problem).")
        lines.append(f"The analyst was not running after {dhaka(alive_until or start)} "
                     "(PC off, restart or crash). The exact stop time isn't known.")
    else:
        lines.append("The analyst kept running, but scans had no market data (internet or Binance problem).")
    lines.append(f"Scanning again since: {dhaka(now)}")
    lines.append(f"Gap: {duration(now - start)}, {missed} scan{'' if missed == 1 else 's'} missed.")

    lines.append("\nSignals during the gap:")
    sig = [x for x in (_signal_line(r, start) for r in signals) if x]
    lines += sig or ["• none open or finished"]
    if sig:
        lines.append("Any update marked ⏪ is a past event. Nothing was traded: this analyst never places orders. "
                     "If you entered a signal yourself, check your exchange.")

    lines.append("\nPrice change during the gap:")
    moves = {s: _change(f, start) for s, f in frames.items()}
    for s in ("BTC/USDT:USDT", "ETH/USDT:USDT"):
        m = moves.get(s)
        lines.append(f"• {coin(s)}: " + ("n/a (gap too long for the saved candles)" if m is None else f"{m:+.2%}"))
    big = sorted(((abs(m), s, m) for s, m in moves.items() if m is not None and not s.startswith(("BTC/", "ETH/"))),
                 reverse=True)[:3]
    if big:
        lines.append("• Biggest movers: " + ", ".join(f"{coin(s)} {m:+.1%}" for _, s, m in big))

    lines.append(f"\nNow: BTC {btc_text}")
    lines.append(f"Scanning {scanned} coins" + (f" ({skipped} skipped: stale or missing data)" if skipped else "")
                 + ". Setups that may have formed during the gap are NOT sent late; only fresh ones are.")
    return "\n".join(lines)


def signals_touched(rows: list[sqlite3.Row], start: datetime) -> list[sqlite3.Row]:
    out = []
    for r in rows:
        if r["status"] in ("pending", "active") or (r["closed_at"] and parse(r["closed_at"]) >= start):
            out.append(r)
    return out
