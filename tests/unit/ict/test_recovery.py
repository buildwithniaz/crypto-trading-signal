"""Recovery report after the analyst was off or had no market data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from signalbot.ict import monitor, recovery
from signalbot.ict.runner import Analyst
from signalbot.ict.store import Store, iso

from test_ict import _row, candles

NOW = datetime(2026, 12, 15, 6, 0, 20, tzinfo=UTC)


def fifteen(start_price: float, end_price: float, end: datetime = NOW, n: int = 300) -> pd.DataFrame:
    ts = pd.date_range(end=pd.Timestamp(end).floor("15min") - pd.Timedelta(minutes=15), periods=n, freq="15min")
    closes = pd.Series([start_price] * (n - 1) + [end_price])
    return pd.DataFrame({"ts": ts, "open": closes, "high": closes, "low": closes, "close": closes, "volume": 1.0})


class Market:
    """Never called: the tests call `recovered` directly."""


def analyst(tmp_path, store: Store) -> Analyst:
    a = Analyst(market=Market(), store=store, transport=None, calendar=object())
    a.resume(tmp_path)
    a.frames = {"BTC/USDT:USDT": fifteen(100, 95), "ETH/USDT:USDT": fifteen(10, 10.5),
                "SOL/USDT:USDT": fifteen(50, 60), "DOGE/USDT:USDT": fifteen(1, 0.99)}
    a.btc_text, a.last_scanned = "4H bullish, 1H bearish", 52
    return a


def reports(store: Store) -> list[str]:
    return [r["text"] for r in store.db.execute("SELECT text FROM messages WHERE kind='recovery'")]


def test_report_after_power_cut_with_signal_outcomes(tmp_path):
    (tmp_path / "last_scan.txt").write_text(iso(NOW - timedelta(hours=5)))
    (tmp_path / "heartbeat.txt").write_text(iso(NOW - timedelta(hours=4, minutes=50)))
    store = Store(":memory:")
    store.add_signal({"setup_key": "k", "symbol": "SUI/USDT:USDT", "direction": "LONG",
                      "created_at": iso(NOW - timedelta(hours=6)), "data_ts": iso(NOW), "source": "x",
                      "entry": 1.0, "stop": 0.9, "targets": [["t", 1.2]], "status": "closed",
                      "valid_until": iso(NOW), "closed_at": iso(NOW - timedelta(hours=2)), "result_r": -1.0,
                      "close_reason": "stop loss", "checked_to": iso(NOW), "details": {}})
    a = analyst(tmp_path, store)
    a.recovered(NOW)
    [text] = reports(store)
    assert "SYSTEM RECOVERY REPORT" in text and "was not running" in text
    assert "Gap: 5h 0m, 4 scans missed" in text
    assert "SUI/USDT LONG: stop loss" in text and "-1.00R" in text
    assert "BTC/USDT: -5.00%" in text and "ETH/USDT: +5.00%" in text and "Biggest movers: SOL/USDT +20.0%" in text
    assert "NOT sent late" in text and "UNTESTED" not in text
    assert (tmp_path / "last_scan.txt").read_text() == iso(NOW)


def test_no_report_for_one_missed_scan_or_first_ever_start(tmp_path):
    store = Store(":memory:")
    a = analyst(tmp_path, store)  # no state files: first ever start
    a.recovered(NOW)
    a.recovered(NOW + timedelta(hours=1))  # the next hourly scan: nothing missed
    a.recovered(NOW + timedelta(hours=1, minutes=30))
    assert reports(store) == []


def test_outage_while_running_is_reported_once(tmp_path):
    store = Store(":memory:")
    a = analyst(tmp_path, store)
    a.recovered(NOW - timedelta(hours=2))
    a.recovered(NOW)  # the scan in between failed
    a.recovered(NOW + timedelta(hours=1))
    [text] = reports(store)
    assert "kept running, but scans had no market data" in text and "Gap: 2h 0m, 1 scan missed." in text


def test_events_carry_their_candle_time_and_late_ones_are_marked():
    row = _row()
    _, events = monitor.step(row, candles([(101, 101.5, 101, 101), (101, 101.5, 99.9, 100.5),
                                            (100.5, 104.2, 100.3, 104)]))
    times = [e.at for e in events]
    assert times[0] == datetime(2026, 12, 10, 12, 1, tzinfo=UTC)  # entry fill
    assert times[1] == datetime(2026, 12, 10, 12, 2, tzinfo=UTC)  # TP1
    assert recovery.late_note(times[0], times[0] + timedelta(minutes=3)) == ""
    assert "PAST EVENT" in recovery.late_note(times[0], times[0] + timedelta(hours=1))


def test_missed_scans_are_counted_and_new_signals_left_out(tmp_path):
    store = Store(":memory:")
    a = analyst(tmp_path, store)
    good = datetime(2026, 12, 15, 16, 0, 46, tzinfo=UTC)
    back = datetime(2026, 12, 15, 19, 0, 39, tzinfo=UTC)  # 17:00 and 18:00 failed
    store.add_signal({"setup_key": "new", "symbol": "CFG/USDT:USDT", "direction": "LONG",
                      "created_at": iso(back), "data_ts": iso(back), "source": "x", "entry": 1.0, "stop": 0.9,
                      "targets": [["t", 1.2]], "status": "pending", "valid_until": iso(back + timedelta(hours=2)),
                      "checked_to": iso(back), "details": {}})
    a.recovered(good)
    a.recovered(back)
    [text] = reports(store)
    assert "Gap: 2h 59m, 2 scans missed." in text
    assert "CFG" not in text.split("Price change")[0] and "none open or finished" in text


def test_one_hour_trigger_labels_sessions_and_hold():
    from signalbot.ict import setup

    hourly = fifteen(100, 101).assign(ts=pd.date_range("2026-12-01", periods=300, freq="1h", tz="UTC"))
    assert setup.bar_label(hourly) == "1H" and setup.bar_label(fifteen(1, 1)) == "15m"
    assert abs(setup.change_4h(hourly) - 0.01) < 1e-12  # 4 bars back on 1H
    levels = setup._liquidity_below(hourly, hourly.iloc[-200:].reset_index(drop=True), hourly.iloc[:5], False)
    assert any(lv.name.startswith("Asian session") for lv in levels)  # 6 hourly candles make a session
    row = _row()
    row["created_at"] = iso(datetime(2026, 12, 10, 12, tzinfo=UTC))
    row["valid_until"] = iso(datetime(2026, 12, 10, 20, tzinfo=UTC))  # 8h entry window -> 192h hold
    ch, _ = monitor.step(row, candles([(101, 101.5, 99.9, 100.5)] + [(100.5, 101, 100, 100.5)] * 3000))
    assert "time exit" not in str(ch.get("close_reason"))
