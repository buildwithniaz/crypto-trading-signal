"""SuperTrend (ST) watch-only strategy: same maths as the backtest, tracking order, cap, silence of the shadow trades."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from signalbot.ict import recovery
from signalbot.ict import supertrend as st
from signalbot.ict.runner import Analyst
from signalbot.ict.store import Store, iso

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _f4(n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.01, n))
    lo = np.minimum(o, c) * (1 - rng.uniform(0, 0.01, n))
    ts = pd.date_range(T0 - timedelta(hours=4 * n), periods=n, freq="4h", tz="UTC")
    return pd.DataFrame({"ts": ts, "open": o, "high": h, "low": lo, "close": c, "volume": 1.0})


def _wf():
    path = Path(r"D:\crypto-ict-test\walkforward\wf.py")
    if not path.exists():
        pytest.skip("backtest code not on this machine")
    spec = importlib.util.spec_from_file_location("wf_bt", path)
    mod = importlib.util.module_from_spec(spec)
    import sys
    argv, sys.argv = sys.argv, ["wf"]
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.argv = argv
    return mod


def test_live_signals_equal_the_backtest():
    wf = _wf()
    total = 0
    for seed in range(8):
        f = _f4(1200, seed)
        d = {"h": f["high"].to_numpy(), "l": f["low"].to_numpy(), "c": f["close"].to_numpy(),
             "full": np.ones(len(f), bool), "cache": {}}
        pc = np.r_[np.nan, d["c"][:-1]]
        d["tr"] = np.maximum(d["h"] - d["l"], np.maximum(np.abs(d["h"] - pc), np.abs(d["l"] - pc)))
        sig, up, dn = wf.st_signals(d, dict(period=7, mult=4, ema=200, sl=3))
        ind = st.indicators(f)
        k = np.arange(len(f)) >= wf.WARM  # the backtest only signals from bar 250
        assert np.array_equal(ind["sig"].to_numpy()[k], sig[k])
        assert np.array_equal(ind["up"].to_numpy(), up) and np.array_equal(ind["dn"].to_numpy(), dn)
        assert np.allclose(ind["atr"].to_numpy()[20:], wf.atr(d, 14)[20:])
        total += int((sig[k] != 0).sum())
    assert total > 0, "the random walks should give some signals to compare"


def _row(direction="LONG", entry=100.0, stop=94.0, bars=None, at=T0):
    return {"id": 1, "symbol": "BTC/USDT:USDT", "direction": direction, "entry": entry, "stop": stop,
            "stop_now": stop, "status": "active", "closed_at": None, "result_r": None, "remaining": 1.0,
            "close_reason": None, "checked_to": iso(at), "created_at": iso(at),
            "details": json.dumps({"decided_to": iso(at), "applied_to": iso(at), "bars": bars or []})}


def _m1(start: datetime, rows: list[tuple[float, float, float]]) -> pd.DataFrame:
    """rows of (open, high, low), one per minute"""
    ts = pd.date_range(start, periods=len(rows), freq="1min", tz="UTC")
    o, h, lo = zip(*rows)
    return pd.DataFrame({"ts": ts, "open": o, "high": h, "low": lo, "close": o, "volume": 1.0})


def test_stop_hit_gives_minus_one_r_after_costs():
    changed, ev = st.step(_row(), _m1(T0, [(100, 101, 99), (99, 99.5, 93)]))
    assert changed["status"] == "closed" and changed["close_reason"] == "stop"
    assert changed["result_r"] == pytest.approx(-1 - 100 * 0.0014 / 6)
    assert changed["checked_to"] == iso(T0 + timedelta(minutes=2))


def test_gap_through_the_stop_fills_at_the_open():
    changed, _ = st.step(_row(), _m1(T0, [(90, 91, 89)]))
    assert changed["result_r"] == pytest.approx((90 - 100) / 6 - 100 * 0.0014 / 6)


def test_waits_at_a_4h_close_until_its_decision_is_known():
    t4 = T0 + timedelta(hours=4)
    candles = _m1(t4 - timedelta(minutes=2), [(100, 101, 99)] * 4)
    changed, ev = st.step(_row(), candles)
    assert not ev and changed["checked_to"] == iso(t4)  # stopped at the 4h close


def test_flip_exits_at_the_open_after_the_4h_close_before_any_stop():
    t4 = T0 + timedelta(hours=4)
    row = _row(bars=[[iso(t4), True, 95.0]])
    changed, ev = st.step(row, _m1(t4 - timedelta(minutes=1), [(100, 101, 99), (103, 104, 50)]))
    assert changed["close_reason"] == "SuperTrend flipped"
    assert changed["result_r"] == pytest.approx(3 / 6 - 100 * 0.0014 / 6)
    assert "flipped" in ev[0].what


def test_new_stop_applies_after_the_4h_close_and_can_move_back():
    t4 = T0 + timedelta(hours=4)
    row = _row(bars=[[iso(t4), False, 92.0]])  # ATR grew: the stop moves further away
    changed, ev = st.step(row, _m1(t4 - timedelta(minutes=1), [(100, 101, 93), (99, 99, 93)]))
    assert changed["status"] == "closed" and changed["close_reason"] == "stop"  # 93 hit the old 94 stop first
    row = _row(bars=[[iso(t4), False, 92.0]])
    changed, ev = st.step(row, _m1(t4, [(99, 99, 93)]))
    assert "status" not in changed and changed["stop_now"] == 92.0
    assert json.loads(changed["details"])["applied_to"] == iso(t4)


def test_short_mirror():
    t4 = T0 + timedelta(hours=4)
    row = _row("SHORT", 100.0, 106.0, bars=[[iso(t4), True, 105.0]])
    changed, _ = st.step(row, _m1(t4, [(97, 98, 96)]))
    assert changed["result_r"] == pytest.approx(3 / 6 - 100 * 0.0014 / 6)
    changed, _ = st.step(_row("SHORT", 100.0, 106.0), _m1(T0, [(101, 107, 100)]))
    assert changed["result_r"] == pytest.approx(-1 - 100 * 0.0014 / 6)


def test_decisions_only_for_new_4h_closes():
    f = _f4(400, 3)
    ind = st.indicators(f)
    at = ind["close_ts"].iat[-3].to_pydatetime()
    row = _row(at=at)
    decs = st.decisions(row, ind)
    assert [d[0] for d in decs] == [iso(x.to_pydatetime()) for x in ind["close_ts"].iloc[-2:]]
    assert decs[-1][2] == pytest.approx(100 - 3 * ind["atr"].iat[-1])


class _Market:
    def __init__(self, frames):
        self.frames = frames

    def candles_uncached(self, sym, tf, limit, now):
        return self.frames[sym]

    def open_at(self, sym, t):
        return 100.0

    def last_price(self, sym):
        return 100.0


def test_cap_sends_three_and_tracks_the_rest_silently(monkeypatch, tmp_path):
    bar = datetime(2026, 12, 21, 8, tzinfo=UTC)
    syms = [f"C{i}/USDT:USDT" for i in range(5)]

    def fake_ind(f4):
        return pd.DataFrame({"close_ts": [pd.Timestamp(bar)], "close": [100.0], "sig": [1], "up": [True],
                             "dn": [False], "atr": [2.0]})

    monkeypatch.setattr(st, "indicators", fake_ind)
    store = Store(tmp_path / "s.sqlite")
    a = Analyst(market=_Market({s: None for s in syms}), store=store, transport=None, calendar=object())
    a.universe = syms
    a.supertrend_tick(bar + timedelta(minutes=1))
    rows = store.all_signals(None)
    assert [r["strategy"] for r in rows] == ["ST"] * 3 + ["ST-SHADOW"] * 2
    assert rows[0]["entry"] == pytest.approx(100.05) and rows[0]["stop"] == pytest.approx(100.05 - 6)
    sent = [m["text"] for m in store.queued() if m["kind"] == "signal"]
    assert len(sent) == 3 and all(st.LABEL in t for t in sent)
    a.supertrend_tick(bar + timedelta(minutes=2))  # same 4h close: nothing new
    assert len(store.all_signals(None)) == 5
    # shadow trades never show up in messages, ICT counts never include ST
    assert store.open_signals() == []
    assert recovery._signal_line(rows[4], bar) is None
    assert "[SuperTrend]" in recovery._signal_line(rows[0], bar)
    text = st.summary("t", store.all_signals("ST"), store.all_signals("ST-SHADOW"))
    assert "Sent signals: 3" in text and "no closed trades yet" in text


def test_no_new_entries_when_the_4h_data_is_late(monkeypatch, tmp_path):
    bar = datetime(2026, 12, 21, 8, tzinfo=UTC)
    monkeypatch.setattr(st, "indicators", lambda f4: pd.DataFrame(
        {"close_ts": [pd.Timestamp(bar)], "close": [1.0], "sig": [1], "up": [True], "dn": [False], "atr": [1.0]}))
    store = Store(tmp_path / "s.sqlite")
    a = Analyst(market=_Market({"X/USDT:USDT": None}), store=store, transport=None, calendar=object())
    a.universe = ["X/USDT:USDT"]
    a.supertrend_tick(bar + timedelta(minutes=45))
    assert store.all_signals(None) == []
