"""T6's fixed rules: 6h bars, momentum, picks, weights and stops."""

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from signalbot.config import load_config
from signalbot.features.library import CoinData
from signalbot.features.timeframes import BAR
from signalbot.marketdata.funding import FundingHistory
from signalbot.scanner import t6
from signalbot.scanner.t6 import Score, choose, is_rebalance, scan_t6, six_hour_bars

CONFIG = load_config()
MONDAY = pd.Timestamp("2026-12-07 00:00", tz="UTC")  # a Monday


def candles(end: pd.Timestamp, days: int, daily: float, seed: int = 0) -> pd.DataFrame:
    """15m candles that grow by `daily` per day, with a little noise."""
    opens = pd.date_range(end - pd.Timedelta(days=days), end - BAR, freq="15min")
    steps = np.full(len(opens), math.log(1 + daily) / 96)
    steps += np.random.default_rng(seed).normal(0, 0.001, len(opens))
    close = 100 * np.exp(np.cumsum(steps))
    first = np.concatenate([[100.0], close[:-1]])
    return pd.DataFrame(
        {
            "open": first,
            "high": np.maximum(first, close) * 1.002,
            "low": np.minimum(first, close) * 0.998,
            "close": close,
            "volume": 1000.0,
        },
        index=opens,
    )


def funding(end: pd.Timestamp) -> FundingHistory:
    times = pd.date_range(end=end - pd.Timedelta(hours=1), periods=200, freq="8h")
    return FundingHistory(pd.Series(0.0001, index=times))


def coin(symbol: str, end: pd.Timestamp, daily: float, seed: int = 0) -> CoinData:
    return CoinData(symbol, candles(end, 60, daily, seed), end, funding(end))


def test_the_rules_are_exactly_as_pre_registered() -> None:
    assert (t6.LOOKBACK_BARS, t6.ATR_BARS, t6.STOP_ATR, t6.TOP) == (120, 14, 2.5, 20)
    assert (t6.LONGS, t6.SHORTS, t6.LONG_SHARE, t6.SHORT_SHARE) == (5, 3, 0.7, 0.3)
    assert t6.SIX_HOURS == pd.Timedelta(hours=6)
    assert t6.HISTORY == timedelta(days=60)


def test_rebalances_are_mondays_at_midnight() -> None:
    assert is_rebalance(MONDAY)
    for other in (MONDAY + BAR, MONDAY + pd.Timedelta(hours=6), MONDAY + pd.Timedelta(days=1)):
        assert not is_rebalance(other)
    assert not is_rebalance(datetime(2026, 12, 6, tzinfo=UTC))  # a Sunday


def test_six_hour_bars_need_every_15m_candle() -> None:
    data = candles(MONDAY, 3, 0.0)
    bars = six_hour_bars(data, MONDAY)
    assert list(bars.index.hour.unique()) == [0, 6, 12, 18] or set(bars.index.hour) == {0, 6, 12, 18}
    last = bars.iloc[-1]
    window = data[data.index >= MONDAY - pd.Timedelta(hours=6)]
    assert last["open"] == window["open"].iloc[0]
    assert last["close"] == window["close"].iloc[-1]
    assert last["high"] == window["high"].max()
    assert last["volume"] == window["volume"].sum()
    gap = data.drop(MONDAY - pd.Timedelta(hours=3))
    assert six_hour_bars(gap, MONDAY).iloc[-1].isna().all()


def test_momentum_and_atr_use_30_days_of_6h_bars() -> None:
    found = t6.score(coin("A", MONDAY, 0.01), 1)
    assert isinstance(found, Score)
    bars = six_hour_bars(coin("A", MONDAY, 0.01).candles, MONDAY)
    assert found.momentum == pytest.approx(bars["close"].iloc[-1] / bars["close"].iloc[-121] - 1)
    assert 0.2 < found.momentum < 0.5  # about 1.01 ** 30 - 1, plus noise
    assert found.atr > 0
    short = CoinData("B", candles(MONDAY, 20, 0.01), MONDAY, funding(MONDAY))
    assert t6.score(short, 1) == "not enough complete 6h bars"


def score(symbol: str, rank: int, momentum: float) -> Score:
    return Score(symbol, rank, momentum, 100.0, 2.0)


def test_picks_caps_weights_and_ties() -> None:
    scores = [score(f"L{i}", i, i / 10) for i in range(1, 7)]
    scores += [score("L7", 7, 0.69)]
    scores += [score(f"S{i}", 10 + i, -i / 10) for i in range(1, 5)]
    scores += [score("TIE-A", 9, 0.7), score("TIE-B", 8, 0.7), score("ZERO", 20, 0.0)]
    picks = choose(scores)
    longs = [(item.symbol, weight) for item, side, weight in picks if side > 0]
    shorts = [(item.symbol, weight) for item, side, weight in picks if side < 0]
    assert [name for name, _ in longs] == ["TIE-B", "TIE-A", "L7", "L6", "L5"]
    assert [name for name, _ in shorts] == ["S4", "S3", "S2"]
    assert all(weight == pytest.approx(0.7 / 5) for _, weight in longs)
    assert all(weight == pytest.approx(0.1) for _, weight in shorts)
    assert sum(weight for _, _, weight in picks) == pytest.approx(1.0)


def test_one_sided_markets_use_only_their_share() -> None:
    picks = choose([score("A", 1, 0.2), score("B", 2, 0.1)])
    assert [(i.symbol, s, w) for i, s, w in picks] == [("A", 1, 0.35), ("B", 1, 0.35)]
    assert choose([score("A", 1, 0.0)]) == []


def test_a_rebalance_scan_picks_from_ranks_1_to_20_only() -> None:
    coins = {
        "UP/USDT:USDT": coin("UP/USDT:USDT", MONDAY, 0.01, 1),
        "DOWN/USDT:USDT": coin("DOWN/USDT:USDT", MONDAY, -0.01, 2),
        "FAR/USDT:USDT": coin("FAR/USDT:USDT", MONDAY, 0.05, 3),
        "EXTRA/USDT:USDT": coin("EXTRA/USDT:USDT", MONDAY, 0.05, 4),
    }
    ranked = [
        ("UP/USDT:USDT", 1), ("DOWN/USDT:USDT", 2), ("FAR/USDT:USDT", 21),
        ("EXTRA/USDT:USDT", None),
    ]
    result = scan_t6(coins.__getitem__, ranked, CONFIG, "test")
    found = {(c.symbol, c.direction, c.weight) for c in result.candidates}
    assert found == {("UP/USDT:USDT", "long", 0.7), ("DOWN/USDT:USDT", "short", 0.3)}
    for item in result.candidates:
        assert item.strategy == "T6" and item.timeframe == "6h"
        assert item.target_r is None and item.time_limit is None
        assert item.stop == pytest.approx(item.price - (1 if item.direction == "long" else -1) * 2.5 * item.atr)
        assert item.past_atr and item.past_volume
        assert item.decision_time == MONDAY.to_pydatetime()


def test_nothing_happens_except_at_a_rebalance() -> None:
    later = MONDAY + pd.Timedelta(hours=4)
    calls: list[str] = []

    def load(symbol: str) -> CoinData:
        calls.append(symbol)
        return coin(symbol, later, 0.01)

    result = scan_t6(load, [("A", 1), ("B", 2)], CONFIG, "test")
    assert result.candidates == [] and result.skipped == {}
    assert calls == ["A"]


def test_stale_or_missing_data_means_no_pick() -> None:
    stale = coin("OLD", MONDAY, 0.02)
    stale = CoinData("OLD", stale.candles.iloc[:-1], MONDAY, stale.funding)
    coins = {"OLD": stale, "UP": coin("UP", MONDAY, 0.01)}
    result = scan_t6(coins.__getitem__, [("UP", 1), ("OLD", 2)], CONFIG, "test")
    assert [c.symbol for c in result.candidates] == ["UP"]
    assert result.skipped == {"OLD": "the latest candle is missing"}
