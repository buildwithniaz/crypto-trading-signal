"""Playbook (PB) strategy: rules match the backtest copy, mirror symmetry, tracking, and separation from ICT."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from signalbot.ict import playbook as pb
from signalbot.ict.store import Store, iso

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _frame(n: int, minutes: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.012, n)))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.006, n))
    lo = np.minimum(o, c) * (1 - rng.uniform(0, 0.006, n))
    ts = pd.date_range(T0, periods=n, freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame({"ts": ts, "open": o, "high": h, "low": lo, "close": c, "volume": 1.0})


def _backtest_rules():
    path = Path(r"D:\crypto-ict-test\pb\pb_rules.py")
    if not path.exists():
        pytest.skip("backtest copy not on this machine")
    spec = importlib.util.spec_from_file_location("pb_rules", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_live_rules_equal_the_backtest_rules():
    bt = _backtest_rules()
    hits = 0
    for seed in range(40):
        f2 = pb.arrays(_frame(900, 120, seed))
        f4 = pb.arrays(_frame(450, 240, seed + 1000))
        assert [z["near"] for z in pb.demand_zones(f4)] == [z["near"] for z in bt.demand_zones(f4)]
        for end in range(300, 900, 7):
            a2 = {k: v[end - 300:end] for k, v in f2.items()}
            for short in (False, True):
                f4s = pb.mirror(f4) if short else f4
                z = pb.demand_zones(f4s)
                a = pb.find(a2, f4, short, z, float(pb.atr(f4s)[-1]))
                b = bt.find(a2, f4, short, z, float(bt.atr(f4s)[-1]))
                assert (a is None) == (b is None)
                if a:
                    hits += 1
                    assert a["entry"] == b["entry"] and a["tps"] == b["tps"] and a["stop_level"] == b["stop_level"]
    assert hits > 0, "the random walks should produce some setups to compare"


def test_mirror_gives_the_same_setup_with_flipped_prices():
    for seed in range(60):
        f2 = pb.arrays(_frame(300, 120, seed))
        f4 = pb.arrays(_frame(200, 240, seed + 500))
        z = pb.demand_zones(f4)
        long_ = pb.find(f2, f4, False, z, float(pb.atr(f4)[-1]))
        short = pb.find(pb.mirror(f2), pb.mirror(f4), True, z, float(pb.atr(f4)[-1]))
        if long_:
            assert short is not None
            assert short["entry"] == pytest.approx(-long_["entry"])
            assert short["tps"] == pytest.approx([-x for x in long_["tps"]])


def test_targets_and_risk_shape():
    for seed in range(200):
        f2 = pb.arrays(_frame(300, 120, seed))
        f4 = pb.arrays(_frame(200, 240, seed + 7))
        for short in (False, True):
            f4s = pb.mirror(f4) if short else f4
            r = pb.find(f2, f4, short, pb.demand_zones(f4s), float(pb.atr(f4s)[-1]))
            if not r:
                continue
            d = -1 if short else 1
            e, sl, tps = r["entry"], r["stop_level"], r["tps"]
            assert (e - sl) * d > 0 and all((tp - e) * d > 0 for tp in tps)
            assert [(tp - e) / (tps[3] - e) for tp in tps] == pytest.approx([0.25, 0.5, 0.7, 1.0])
            assert abs(tps[2] - e) >= 2.0 * abs(e - sl) - 1e-9


def _row(direction="LONG", entry=100.0, level=98.0, tps=(101.0, 102.0, 102.8, 104.0), inside=False):
    return {"id": 1, "symbol": "X/USDT:USDT", "direction": direction, "entry": entry, "stop": level,
            "targets": json.dumps([[f"TP{k}", p] for k, p in enumerate(tps, 1)]), "status": "pending",
            "created_at": iso(T0), "valid_until": iso(T0 + timedelta(hours=12)), "filled_at": None,
            "closed_at": None, "tp_hits": 0, "stop_now": None, "remaining": 1.0, "realised_r": 0.0,
            "result_r": None, "close_reason": None, "checked_to": iso(T0),
            "details": json.dumps({"inside_tp1": inside})}


def _candles(rows, start=T0):
    return pd.DataFrame([{"ts": pd.Timestamp(start + timedelta(minutes=i)), "open": c, "high": h, "low": lo,
                          "close": c} for i, (h, lo, c) in enumerate(rows)])


def _apply(row, rows, start=T0):
    changed, events = pb.step(row, _candles(rows, start))
    row = {**row, **changed}
    return row, events


def test_wick_through_stop_level_does_not_stop_but_a_2h_close_does():
    row = _row()
    start = T0 + timedelta(minutes=100)  # 01:40; minute 19 ends at 02:00
    rows = [(100.5, 99.9, 100.2)] + [(100.3, 97.0, 99.5)] + [(99.8, 99.0, 99.5)] * 17 + [(99.6, 97.5, 97.6)]
    row, ev = _apply(row, rows, start)
    assert row["status"] == "closed" and row["close_reason"] == "2h close beyond the stop level"
    unit = 1.5 * 2.0
    assert row["result_r"] == pytest.approx((97.6 - 100) / unit - 100 * pb.ROUND_TRIP_COST / unit)


def test_scale_out_and_trailing():
    row = _row()
    rows = [(100.5, 99.9, 100.2), (101.2, 100.5, 101.0), (102.1, 101.0, 102.0), (103.0, 101.5, 102.9),
            (102.9, 100.9, 101.0)]
    row, ev = _apply(row, rows)
    assert row["tp_hits"] == 3 and row["status"] == "closed" and row["close_reason"] == "trailed stop"
    unit = 3.0
    expect = 0.25 * (1 + 2 + 2.8) / unit + 0.25 * (101 - 100) / unit - 100 * pb.ROUND_TRIP_COST / unit
    assert row["result_r"] == pytest.approx(expect)


def test_tp1_cancels_only_after_price_was_on_the_zone_side():
    row = _row()  # price above TP1 when sent
    row, _ = _apply(row, [(101.5, 101.1, 101.3)])
    assert row["status"] == "pending"
    row, _ = _apply(row, [(101.0, 100.6, 100.8), (101.2, 100.8, 101.1)], T0 + timedelta(minutes=1))
    assert row["status"] == "cancelled" and row["close_reason"] == "TP1 reached before entry"


def test_stall_exit_after_six_2h_closes():
    row = _row()
    row, _ = _apply(row, [(100.4, 99.95, 100.3)])
    for k in range(6):
        end = T0 + timedelta(hours=2 * (k + 1))
        row, _ = _apply(row, [(100.5, 99.5, 100.3)], end - timedelta(minutes=1))
    assert row["status"] == "closed" and row["close_reason"] == "no TP1 after 6 2h candles"


def test_short_mirror_tracking():
    row = _row("SHORT", 100.0, 102.0, (99.0, 98.0, 97.2, 96.0))
    row, _ = _apply(row, [(100.1, 99.5, 99.8), (99.0, 95.9, 96.0)])
    assert row["status"] == "closed" and row["tp_hits"] == 4 and row["result_r"] > 0


def test_store_keeps_strategies_apart(tmp_path):
    db = tmp_path / "s.sqlite"
    s = Store(db)
    base = {"symbol": "X/USDT:USDT", "direction": "LONG", "created_at": iso(T0), "data_ts": iso(T0), "source": "t",
            "entry": 1.0, "stop": 0.9, "targets": [["TP1", 1.1]], "status": "pending", "valid_until": iso(T0),
            "checked_to": iso(T0), "details": {}}
    s.add_signal({**base, "setup_key": "ict"})
    s.add_signal({**base, "setup_key": "pb", "strategy": "PB"})
    assert [r["setup_key"] for r in s.open_signals()] == ["ict"]
    assert [r["setup_key"] for r in s.open_signals("PB")] == ["pb"]
    assert len(s.open_signals(None)) == 2 and len(s.all_signals()) == 1
    assert len(s.signals_between(T0 - timedelta(1), T0 + timedelta(1), "PB")) == 1
    s.db.close()
    assert len(Store(db).all_signals(None)) == 2  # reopening an existing file keeps working


def test_old_database_gets_the_strategy_column(tmp_path):
    import sqlite3
    db = tmp_path / "old.sqlite"
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE signals (id INTEGER PRIMARY KEY, setup_key TEXT UNIQUE NOT NULL, status TEXT);"
                      "INSERT INTO signals (setup_key, status) VALUES ('a', 'pending');")
    con.commit()
    con.close()
    assert Store(db).db.execute("SELECT strategy FROM signals").fetchone()[0] == "ICT"


def test_messages_and_chart(tmp_path):
    s = pb.Setup("SHORT", 100.0, 102.0, [99.0, 98.0, 97.2, 96.0], (100.0, 102.0), 95.0,
                 pd.Timestamp(T0), pd.Timestamp(T0 + timedelta(hours=4)), 97.0, (95.5, 96.5),
                 pd.Timestamp(T0 + timedelta(hours=10)))
    cap, det = pb.signal_text("X/USDT:USDT", s, 99.5, T0, T0 + timedelta(hours=12), "none", "n/a")
    assert "PLAYBOOK" in cap and pb.LABEL in cap and "CLOSE above 102" in cap and "Supply zone" in det
    path = pb.draw("X/USDT:USDT", _frame(120, 120, 1), s, tmp_path / "c.png")
    assert path.exists()
    assert "Only 0" not in pb.summary("t", [])
