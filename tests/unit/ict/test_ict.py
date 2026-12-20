"""Tests for the ICT analyst, with a hand-built long setup and its mirror image."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from signalbot.ict import chart, messages, monitor, setup
from signalbot.ict import structure as st
from signalbot.ict.data import closed_only
from signalbot.ict.sessions import Calendar, upcoming_opens
from signalbot.ict.store import Store, iso
from signalbot.ict.telegram import Rejected, flush

END = pd.Timestamp("2026-12-10 12:00", tz="UTC")  # close of the last 15m bar


def frame(closes, tf_min, end=END, wick=0.3, vols=None) -> pd.DataFrame:
    closes = np.asarray(closes, float)
    opens = np.r_[closes[0], closes[:-1]]
    hi = np.maximum(opens, closes) + wick
    lo = np.minimum(opens, closes) - wick
    n = len(closes)
    ts = pd.date_range(end=end - pd.Timedelta(minutes=tf_min), periods=n, freq=f"{tf_min}min")
    return pd.DataFrame({"ts": ts, "open": opens, "high": hi, "low": lo, "close": closes,
                         "volume": vols if vols is not None else np.full(n, 100.0)})


def uptrend(n, tf_min, lo, hi):
    i = np.arange(n)
    return frame(lo + (hi - lo) * i / n + 3 * np.sin(i / 2.5), tf_min, wick=0.5)


def long_setup_frames() -> dict[str, pd.DataFrame]:
    # 15m: a range with an old untaken high at 108, a swing low at 100, then
    # a drop that sweeps 100, and a strong rally that breaks the last lower high.
    base = list(100 + 4 + 2 * np.sin(np.arange(200) / 4))  # oscillates 102..106
    base[60] = 108.0  # old high: target liquidity
    path = base + [104, 103, 102, 101, 100.6, 101.5, 102.4, 103.0, 102.0, 101.2, 100.8, 101.0]  # leg down
    path += [101.3, 102.0, 103.2, 102.2, 101.6]  # lower high ~103.5, then down
    path += [100.2]  # sweep bar: wick below lows, closes back above
    path += [101.0, 101.8, 104.5]  # displacement: last close breaks the lower high
    df = frame(path, 15)
    n = len(df)
    sweep = n - 4
    df.loc[sweep, "low"] = 98.9  # wick through the sell-side liquidity near 100
    df.loc[n - 1, "open"] = 101.9
    df.loc[n - 1, "low"] = 101.85
    df.loc[n - 3, "high"] = 101.3  # gap: low[n-1] > high[n-3]
    df.loc[n - 1, "volume"] = 400.0
    f1h = uptrend(200, 60, 95, 115)
    f1h.loc[f1h.index[-72:], "high"] = np.maximum(f1h["high"].iloc[-72:], 0)  # unchanged
    f1h.loc[f1h.index[-30], "high"] = 120.0  # range high, so entry sits in discount
    f1h.loc[f1h.index[-20], "low"] = 97.0
    return {"15m": df, "1h": f1h, "4h": uptrend(200, 240, 60, 110), "1d": uptrend(120, 1440, 40, 110)}


def test_swings_need_confirmation_bars():
    df = frame([1, 2, 5, 2, 1, 2, 3], 15, wick=0)
    df["high"] = [1, 2, 5, 2, 1, 2, 3]
    df["low"] = df["high"] - 0.5
    sw = st.swings(df, 2)
    assert [(s.idx, s.kind, s.confirmed_at) for s in sw if s.kind == "high"] == [(2, "high", 4)]


def test_structure_bull_after_break():
    trend, breaks = st.structure(uptrend(200, 240, 60, 110), 2)
    assert trend == "bull" and breaks


def test_fvg_detection():
    df = frame([10, 11, 14], 15, wick=0.1)
    gaps = st.fvgs(df)
    assert gaps and gaps[0].direction == "bull" and gaps[0].low < gaps[0].high


def test_closed_only_drops_forming_candle():
    now = datetime(2026, 12, 10, 12, 7, tzinfo=UTC)
    rows = [[int(pd.Timestamp("2026-12-10 11:45", tz="UTC").timestamp() * 1000), 1, 2, 0.5, 1.5, 10],
            [int(pd.Timestamp("2026-12-10 12:00", tz="UTC").timestamp() * 1000), 1, 2, 0.5, 1.5, 10]]
    df = closed_only(rows, "15m", now)
    assert len(df) == 1 and df["ts"].iat[0] == pd.Timestamp("2026-12-10 11:45", tz="UTC")


def test_hand_built_long_setup_is_found():
    fr = long_setup_frames()
    res = setup.find_long(fr["15m"], fr["1h"], fr["4h"], fr["1d"])
    assert res.candidate is not None, res.reason
    c = res.candidate
    assert c.direction == "LONG"
    assert c.stop < c.sweep_price <= 98.9
    assert c.entry_low < c.entry < c.entry_high
    assert c.targets[0][1] > c.entry and c.best_r >= 2
    assert all(a[1] < b[1] for a, b in zip(c.targets, c.targets[1:]))


def test_mirror_gives_the_same_short():
    fr = long_setup_frames()
    long = setup.analyse(fr)[0].candidate
    mirrored = {k: setup.mirror(v) for k, v in fr.items()}
    short = setup.analyse(mirrored)[1].candidate
    assert long is not None and short is not None and short.direction == "SHORT"
    assert short.entry == pytest.approx(-long.entry)
    assert short.stop == pytest.approx(-long.stop)
    assert [p for _, p in short.targets] == pytest.approx([-p for _, p in long.targets])
    assert short.entry_low < short.entry_high


def test_no_signal_without_htf_bias():
    fr = long_setup_frames()
    down = setup.mirror(fr["4h"])
    down[["open", "high", "low", "close"]] += 300  # keep prices positive, trend now down
    res = setup.find_long(fr["15m"], fr["1h"], down, fr["1d"])
    assert res.candidate is None and res.reason == "4H bias conflict"


def test_future_candles_do_not_change_past_swings():
    df = uptrend(150, 15, 100, 120)
    early = {(s.idx, s.kind) for s in st.swings(df.iloc[:100], 2) if s.confirmed_at < 100}
    later = {(s.idx, s.kind) for s in st.swings(df, 2) if s.confirmed_at < 100}
    assert early == later


def _row(direction="LONG", entry=100.0, stop=98.0, targets=(104, 106, 108)):
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    return {"id": 1, "direction": direction, "entry": entry, "stop": stop,
            "targets": json.dumps([[f"t{i}", t] for i, t in enumerate(targets)]),
            "status": "pending", "valid_until": iso(now + timedelta(hours=2)), "filled_at": None,
            "closed_at": None, "tp_hits": 0, "stop_now": stop, "remaining": 1.0, "realised_r": 0.0,
            "result_r": None, "close_reason": None, "checked_to": iso(now)}


def candles(rows):
    ts = pd.date_range("2026-12-10 12:00", periods=len(rows), freq="1min", tz="UTC")
    return pd.DataFrame({"ts": ts, "open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows], "volume": 1.0})


def test_monitor_fill_then_targets_and_trailing():
    row = _row()
    ch, ev = monitor.step(row, candles([(101, 101.5, 99.9, 100.5), (100.5, 104.2, 100.3, 104),
                                        (104, 106.5, 103.8, 106), (106, 106.2, 103.5, 103.9)]))
    row.update(ch)
    assert row["status"] == "closed" and row["tp_hits"] == 2
    # 1/3 at 2R + 1/3 at 3R + 1/3 stopped at TP1 (2R) = 7/3 R, minus costs
    cost = 100 * setup.ROUND_TRIP_COST / 2
    assert row["result_r"] == pytest.approx(7 / 3 - cost)
    assert any("TP1" in e.what for e in ev)


def test_monitor_stop_assumed_first_in_same_candle():
    row = _row()
    ch, _ = monitor.step(row, candles([(101, 101, 99.5, 100), (100, 104.5, 97.5, 99)]))
    row.update(ch)
    assert row["status"] == "closed" and row["result_r"] < -1


def test_monitor_cancel_when_tp1_reached_first_and_expiry():
    row = _row()
    ch, _ = monitor.step(row, candles([(101, 104.5, 100.5, 104)]))
    assert ch["status"] == "cancelled"
    row = _row()
    row["valid_until"] = iso(datetime(2026, 12, 10, 12, 1, tzinfo=UTC))
    ch, _ = monitor.step(row, candles([(101, 101.5, 100.5, 101), (101, 101.5, 100.5, 101)]))
    assert ch["status"] == "cancelled" and "expired" in ch["close_reason"]


def test_monitor_short_mirror():
    row = _row("SHORT", 100.0, 102.0, (96, 94, 92))
    ch, _ = monitor.step(row, candles([(99, 100.1, 98.9, 99.5), (99.5, 99.6, 91.9, 92)]))
    row.update(ch)
    assert row["status"] == "closed" and row["tp_hits"] == 3
    assert row["result_r"] == pytest.approx((2 + 3 + 4) / 3 - 100 * setup.ROUND_TRIP_COST / 2)


def test_sessions_follow_dst():
    summer = datetime(2026, 7, 1, 6, 30, tzinfo=UTC)  # London opens 07:00 UTC in summer
    winter = datetime(2026, 12, 1, 7, 30, tzinfo=UTC)  # 08:00 UTC in winter
    assert any(s.name == "London" and t.hour == 7 for s, t in upcoming_opens(summer, timedelta(minutes=40)))
    assert any(s.name == "London" and t.hour == 8 for s, t in upcoming_opens(winter, timedelta(minutes=40)))


def test_calendar_blocks_around_high_impact_usd():
    at = datetime(2026, 12, 10, 13, 30, tzinfo=UTC)
    cal = Calendar(fetch=lambda: [{"title": "CPI m/m", "country": "USD", "impact": "High",
                                   "date": at.isoformat()},
                                  {"title": "Other", "country": "EUR", "impact": "High",
                                   "date": at.isoformat()}])
    cal.refresh(at - timedelta(hours=1))
    assert cal.blocking(at - timedelta(minutes=30)).title == "CPI m/m"
    assert cal.blocking(at - timedelta(minutes=50)) is None
    assert cal.blocking(at + timedelta(minutes=31)) is None


def test_messages_carry_label_and_chart_draws(tmp_path):
    fr = long_setup_frames()
    c = setup.find_long(fr["15m"], fr["1h"], fr["4h"], fr["1d"]).candidate
    now = datetime(2026, 12, 10, 12, 0, 30, tzinfo=UTC)
    cap, detail = messages.final_signal("BTC/USDT:USDT", c, messages.Context(price=c.entry_high + 1), now,
                                        now + timedelta(hours=2))
    assert messages.LABEL in cap and len(cap) <= 1024
    assert "S.L" in cap and "TARGETS" in cap and "Checklist" in detail and "TP1" in detail
    png = chart.draw("BTC/USDT:USDT", fr["15m"], c, tmp_path / "c.png")
    assert png.exists() and png.stat().st_size > 10_000


class FakeTransport:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    def send(self, text, photo, reply_to):
        if self.error:
            raise self.error
        self.sent.append((text, photo, reply_to))
        return len(self.sent)


def test_store_never_queues_or_resends_twice():
    s = Store(":memory:")
    now = datetime(2026, 12, 10, tzinfo=UTC)
    assert s.queue("a", "status", "hi", now)
    assert not s.queue("a", "status", "hi again", now)
    t = FakeTransport(error=TimeoutError())
    flush(s, t)
    assert s.db.execute("SELECT status FROM messages").fetchone()[0] == "unconfirmed"
    ok = FakeTransport()
    flush(s, ok)
    assert ok.sent == []


def test_rejected_marks_failed_and_continues():
    s = Store(":memory:")
    now = datetime(2026, 12, 10, tzinfo=UTC)
    s.queue("a", "status", "x", now)
    flush(s, FakeTransport(error=Rejected("400")))
    assert s.db.execute("SELECT status FROM messages").fetchone()[0] == "failed"


def test_watch_lists_only_near_triggers():
    near = setup.Watch("LONG", ["x"], 99.0, trigger=101.0, price=100.0, atr=0.5)
    far = setup.Watch("LONG", ["x"], 99.0, trigger=113.0, price=100.0, atr=0.5)
    assert near.distance_atr == pytest.approx(2.0) and near.distance_atr <= setup.MAX_WATCH_ATR
    assert far.distance_atr > setup.MAX_WATCH_ATR
