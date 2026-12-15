"""Signal lifecycle on 1m candles: fill, cancel, TP hits, stop, time exit. Results in R after costs.

Tracking rule (fixed, so results are comparable):
- Entry is a limit at the zone midpoint. If TP1 or the stop is reached first, or the
  validity window ends, the signal is cancelled and doesn't count as a trade.
- Exit 1/3 at TP1, 1/3 at TP2, the rest at TP3 (split equally if there are fewer targets).
- After TP1 the stop moves to entry; after TP2 it moves to TP1. Max hold 48 hours for 15m signals,
  8 days for 1H signals (24 times the entry window).
- If one 1m candle touches both the stop and a target, the stop is assumed first.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from signalbot.ict.setup import ROUND_TRIP_COST
from signalbot.ict.store import iso, parse

HOLD_PER_ENTRY_HOUR = 24  # max hold = 24 x the entry window: 2h -> 48h (15m), 8h -> 192h (1H)


@dataclass
class Event:
    what: str
    extra: str = ""
    at: datetime | None = None  # open time of the 1m candle where it happened


def shares(n_targets: int) -> list[float]:
    k = min(3, n_targets)
    return [1 / k] * k


def step(row: sqlite3.Row | dict, candles: pd.DataFrame) -> tuple[dict, list[Event]]:
    """Advance one signal over new closed 1m candles. Returns changed fields and events."""
    s = dict(row)
    d = 1 if s["direction"] == "LONG" else -1
    targets = [px for _, px in json.loads(s["targets"])] if isinstance(s["targets"], str) else [px for _, px in s["targets"]]
    entry, stop0 = s["entry"], s["stop"]
    risk = abs(entry - stop0)
    cost_r = abs(entry) * ROUND_TRIP_COST / risk
    plan = shares(len(targets))
    events: list[Event] = []
    valid_until = parse(s["valid_until"])
    max_hold = (valid_until - parse(s["created_at"])) * HOLD_PER_ENTRY_HOUR if s.get("created_at") else timedelta(hours=48)

    def beyond(price: float, level: float) -> bool:  # price reached level in trade direction
        return (price - level) * d >= 0

    t = None

    def stamp() -> None:
        for e in events:
            if e.at is None:
                e.at = t

    for _, c in candles.iterrows():
        stamp()
        t = c["ts"].to_pydatetime()
        hi, lo = (c["high"], c["low"]) if d == 1 else (c["low"], c["high"])  # favourable, adverse
        if s["status"] == "pending":
            if t >= valid_until:
                s.update(status="cancelled", closed_at=iso(t), close_reason="expired: entry not filled in time")
                events.append(Event("⌛ Signal expired — entry was not filled. Don't enter now."))
                break
            # The stop is beyond the entry, so reaching it means the entry filled first.
            if (lo - entry) * d <= 0:  # touched the entry
                s.update(status="active", filled_at=iso(t), stop_now=stop0, remaining=1.0, realised_r=0.0)
                events.append(Event("✅ Entry zone reached — limit entry would be filled now.",
                                    f"Entry {entry:.6g}, stop {stop0:.6g}."))
                # fall through to manage the same candle conservatively
            elif (hi - targets[0]) * d >= 0:
                s.update(status="cancelled", closed_at=iso(t), close_reason="TP1 reached before entry")
                events.append(Event("🚫 Cancelled — price reached TP1 without filling the entry. Don't chase."))
                break
            else:
                continue
        if s["status"] == "active":
            stop_now = s["stop_now"]
            if (lo - stop_now) * d <= 0:
                r = s["remaining"] * (stop_now - entry) * d / risk
                total = s["realised_r"] + r - cost_r
                reason = "stop loss" if s["tp_hits"] == 0 else "stop after targets (trailed)"
                s.update(status="closed", closed_at=iso(t), result_r=total, remaining=0.0, close_reason=reason)
                events.append(Event(("🛑 Stop loss hit." if s["tp_hits"] == 0 else "🛡 Trailed stop hit."),
                                    f"Result for the tracked plan: {total:+.2f}R after costs."))
                break
            while s["tp_hits"] < len(plan) and beyond(hi, targets[s["tp_hits"]]):
                k = s["tp_hits"]
                part = plan[k]
                s["realised_r"] += part * (targets[k] - entry) * d / risk
                s["remaining"] = max(0.0, s["remaining"] - part)
                s["tp_hits"] = k + 1
                if k == 0:
                    s["stop_now"] = entry
                    tip = "Suggestion: take partial profit and move the stop to break-even."
                else:
                    s["stop_now"] = targets[k - 1]
                    tip = f"Suggestion: trail the stop to {targets[k - 1]:.6g}."
                events.append(Event(f"🎯 TP{k + 1} reached ({targets[k]:.6g}).", tip))
            if s["remaining"] <= 1e-9:
                total = s["realised_r"] - cost_r
                s.update(status="closed", closed_at=iso(t), result_r=total, close_reason="all targets")
                events.append(Event("🏁 Final tracked target reached. Trade complete.",
                                    f"Result for the tracked plan: {total:+.2f}R after costs."))
                break
            if s["filled_at"] and t - parse(s["filled_at"]) >= max_hold:
                r = s["remaining"] * (c["close"] - entry) * d / risk
                total = s["realised_r"] + r - cost_r
                s.update(status="closed", closed_at=iso(t), result_r=total, remaining=0.0, close_reason=f"{max_hold / timedelta(hours=1):.0f}h time exit")
                events.append(Event(f"⏱ {max_hold / timedelta(hours=1):.0f}h passed — tracked plan closes at market.",
                                    f"Result: {total:+.2f}R after costs."))
                break
    stamp()
    if len(candles):
        s["checked_to"] = iso(candles["ts"].iat[-1].to_pydatetime() + timedelta(minutes=1))
    changed = {k: v for k, v in s.items() if k in row.keys() and row[k] != v}
    return changed, events
