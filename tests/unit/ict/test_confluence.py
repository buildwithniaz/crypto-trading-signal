"""Extra confirmations: indicator sanity, grouping, and that they never break on short or missing data."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from signalbot.ict import confluence as cf

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def frame(closes, minutes=60, vol=100.0) -> pd.DataFrame:
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"ts": pd.date_range(T0, periods=len(c), freq=f"{minutes}min", tz="UTC"), "open": o,
                         "high": np.maximum(o, c) * 1.002, "low": np.minimum(o, c) * 0.998, "close": c, "volume": vol})


def test_bullish_engulfing_and_hammer():
    df = frame(np.linspace(100, 90, 30))
    df.loc[28, ["open", "close", "high", "low"]] = [91, 90, 91.1, 89.9]
    df.loc[29, ["open", "close", "high", "low"]] = [89.8, 91.5, 91.6, 89.7]
    assert ("bullish engulfing", cf.BULL) in cf.candle_patterns(df)
    df.loc[29, ["open", "close", "high", "low"]] = [90.0, 90.2, 90.25, 88.0]
    assert ("hammer / bullish pin bar", cf.BULL) in cf.candle_patterns(df)


def test_volume_profile_finds_the_busy_price():
    df = frame([100] * 50 + [110] * 10)
    df.loc[:49, "volume"] = 1000.0
    poc, val, vah = cf.volume_profile(df)
    assert 99 <= poc <= 101 and val <= poc <= vah


def test_resample_drops_the_forming_period():
    d1 = frame(np.linspace(1, 2, 400), minutes=1440)
    wk = cf.resample(d1, "W-SUN")
    assert wk["ts"].iat[-1] + pd.Timedelta(days=7) <= d1["ts"].iat[-1] + pd.Timedelta(days=1)


def test_uptrend_reads_bullish_and_groups_do_not_double_count():
    rng = np.random.default_rng(1)
    up = 100 * np.exp(np.cumsum(0.003 + rng.normal(0, 0.004, 400)))
    inp = cf.Inputs(trigger=frame(up), h1=frame(up), h4=frame(up, 240), d1_long=frame(up, 1440),
                    m15=frame(up[-200:], 15), m5=frame(up[-200:], 5), funding=0.0001, oi_change_4h=0.0)
    items = cf.compute(inp, "LONG", float(up[-1]) * 0.99)
    v = cf.verdicts(items, "LONG")
    assert v["trend"] == "agrees" and cf.verdicts(items, "SHORT")["trend"] == "against"
    text = cf.text(items, "LONG", "X/USDT")
    assert "INFO ONLY" in text and len(text) <= 4000
    assert set(cf.summary(items, "LONG")) == {"groups", "items"}


def test_missing_or_short_data_is_fine():
    items = cf.compute(cf.Inputs(trigger=frame([100, 101, 102])), "SHORT", 101.0)
    assert cf.text(items, "SHORT", "X/USDT")
