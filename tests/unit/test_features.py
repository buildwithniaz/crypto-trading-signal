"""Feature values, checked by hand or against a simple, separate version."""

import math

import numpy as np
import pandas as pd
import pytest
from lookahead import START, make_market

from signalbot.features.funding import funding_features
from signalbot.features.indicators import atr, ema, macd, relative_volume, rsi, true_range
from signalbot.features.library import CoinData, compute_features
from signalbot.features.patterns import candlesticks
from signalbot.features.structure import market_structure, swings, zones
from signalbot.features.timeframes import build_bars, latest_known
from signalbot.features.vwap import anchored_vwap, session_vwap
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.oi import STATUS_CODES, OpenInterestHistory
from signalbot.marketdata.oi_check import run_checks

M15 = pd.Timedelta(minutes=15)
HOUR = pd.Timedelta(hours=1)


def make_bars(rows: list[tuple[float, ...]], step: str = "1h") -> pd.DataFrame:
    """(open, high, low, close) or (open, high, low, close, volume), by close time."""
    full = [(*row, 1.0)[:5] for row in rows]
    index = pd.date_range(START + pd.Timedelta(step), periods=len(rows), freq=step)
    return pd.DataFrame(full, columns=["open", "high", "low", "close", "volume"], index=index)


def from_lows(lows: list[float]) -> pd.DataFrame:
    return make_bars([(low + 5, low + 10, low, low + 5) for low in lows])


# --- timeframes ---------------------------------------------------------------


def test_bars_are_known_at_their_close_and_need_every_part() -> None:
    market = make_market(days=2)
    candles = market.candles["A"]
    bars = build_bars(candles, market.end)
    assert bars["15m"].index[0] == START + M15
    for step, count in (("30m", 2), ("1h", 4), ("4h", 16)):
        first = candles.iloc[:count]
        row = bars[step].iloc[0]
        assert bars[step].index[0] == START + count * M15
        assert row["open"] == first["open"].iloc[0]
        assert row["high"] == first["high"].max()
        assert row["low"] == first["low"].min()
        assert row["close"] == first["close"].iloc[-1]
        assert row["volume"] == pytest.approx(first["volume"].sum())
        assert bars[step].index[-1] == market.end

    missing = candles.drop(candles.index[5])  # 01:15
    bars = build_bars(missing, market.end)
    assert bars["15m"].loc[START + 6 * M15].isna().all()
    assert bars["30m"].loc[START + 6 * M15].isna().all()
    assert bars["1h"].loc[START + 2 * HOUR].isna().all()
    assert bars["4h"].loc[START + 4 * HOUR].isna().all()
    assert bars["4h"].loc[START + 8 * HOUR].notna().all()


def test_unfinished_bars_are_left_out() -> None:
    candles = make_market(days=1).candles["A"]
    bars = build_bars(candles, START + 5 * HOUR + 50 * pd.Timedelta(minutes=1))
    assert bars["15m"].index[-1] == START + 5 * HOUR + 3 * M15
    assert bars["1h"].index[-1] == START + 5 * HOUR
    assert bars["4h"].index[-1] == START + 4 * HOUR


def test_bad_candle_indexes_are_refused() -> None:
    candles = make_market(days=1).candles["A"]
    for bad in (
        candles.iloc[::-1],
        pd.concat([candles.iloc[:1], candles]),
        candles.set_axis(candles.index + pd.Timedelta(minutes=1)),
    ):
        with pytest.raises(ValueError, match="candles must be"):
            build_bars(bad, START + 24 * HOUR)


def test_latest_known_changes_exactly_at_the_close_and_never_uses_an_older_bar() -> None:
    values = pd.DataFrame(
        {"x": [1.0, np.nan, 3.0]}, index=pd.date_range(START + HOUR, periods=3, freq="1h")
    )
    times = pd.date_range(START + 3 * M15, START + 4 * HOUR, freq="15min")
    joined = latest_known(values, times, "1h")["x"]
    assert math.isnan(joined[START + 3 * M15])
    assert (joined[START + HOUR : START + 2 * HOUR - M15] == 1.0).all()
    assert joined[START + 2 * HOUR : START + 3 * HOUR - M15].isna().all()
    assert (joined[START + 3 * HOUR : START + 4 * HOUR - M15] == 3.0).all()
    assert math.isnan(joined[START + 4 * HOUR])  # the 04:00 bar is missing


def test_coin_without_candles_gives_empty_tables() -> None:
    empty = make_market(days=1).candles["A"].iloc[:0]
    result = compute_features(CoinData("A", empty, START + HOUR))
    assert all(table.empty for table in result.values())


# --- indicators ---------------------------------------------------------------


@pytest.fixture(scope="module")
def bars() -> pd.DataFrame:
    market = make_market(days=5)
    return build_bars(market.candles["A"], market.end)["15m"]


def simple_ema(values: list[float], weight: float) -> list[float]:
    result = [values[0]]
    for value in values[1:]:
        result.append(result[-1] + weight * (value - result[-1]))
    return result


def assert_matches(found: pd.Series, expected: list[float], warmup: int) -> None:
    assert found.iloc[:warmup].isna().all()
    np.testing.assert_allclose(found.iloc[warmup:], expected[warmup:], rtol=1e-9)


@pytest.mark.parametrize("length", [20, 50, 200])
def test_ema(bars: pd.DataFrame, length: int) -> None:
    expected = simple_ema(list(bars["close"]), 2 / (length + 1))
    assert_matches(ema(bars["close"], length), expected, length - 1)


def test_rsi(bars: pd.DataFrame) -> None:
    close = list(bars["close"])
    changes = [b - a for a, b in zip(close, close[1:], strict=False)]
    gains = simple_ema([max(c, 0) for c in changes], 1 / 14)
    losses = simple_ema([max(-c, 0) for c in changes], 1 / 14)
    expected = [math.nan] + [
        100 - 100 / (1 + g / lo) for g, lo in zip(gains, losses, strict=True)
    ]
    assert_matches(rsi(bars["close"]), expected, 14)


def test_rsi_limits() -> None:
    index = pd.date_range(START, periods=30, freq="1h")
    assert rsi(pd.Series(5.0, index=index)).iloc[-1] == 50
    assert rsi(pd.Series(np.arange(1.0, 31), index=index)).iloc[-1] == 100
    assert rsi(pd.Series(np.arange(30.0, 0, -1), index=index)).iloc[-1] == 0


def test_true_range_and_atr(bars: pd.DataFrame) -> None:
    rows = list(bars[["high", "low", "close"]].itertuples(index=False))
    ranges = [
        max(now.high - now.low, abs(now.high - before.close), abs(now.low - before.close))
        for before, now in zip(rows, rows[1:], strict=False)
    ]
    assert_matches(true_range(bars), [math.nan, *ranges], 1)
    assert_matches(atr(bars), [math.nan, *simple_ema(ranges, 1 / 14)], 14)


def test_macd(bars: pd.DataFrame) -> None:
    close = list(bars["close"])
    fast, slow = simple_ema(close, 2 / 13), simple_ema(close, 2 / 27)
    line = [a - b for a, b in zip(fast, slow, strict=True)]
    result = macd(bars["close"])
    assert_matches(result["macd"], line, 25)
    signal = [math.nan] * 25 + simple_ema(line[25:], 2 / 10)
    assert_matches(result["macd_signal"], signal, 33)
    assert_matches(
        result["macd_hist"], [a - b for a, b in zip(line, signal, strict=True)], 33
    )


def test_relative_volume_excludes_the_current_bar() -> None:
    index = pd.date_range(START, periods=21, freq="1h")
    volume = pd.Series([10.0] * 20 + [30.0], index=index)
    result = relative_volume(volume)
    assert result.iloc[:20].isna().all()
    assert result.iloc[20] == pytest.approx(3.0)


def test_missing_bar_gives_no_value_but_keeps_averages(bars: pd.DataFrame) -> None:
    broken = bars.copy()
    broken.iloc[300] = np.nan
    for result in (ema(broken["close"], 20), rsi(broken["close"]), atr(broken)):
        assert math.isnan(result.iloc[300])
        assert not math.isnan(result.iloc[302])
    assert true_range(broken).iloc[[300, 301]].isna().all()
    assert relative_volume(broken["volume"]).iloc[300:321].isna().all()


# --- structure ----------------------------------------------------------------


def test_swing_appears_only_on_the_second_bar_after_it() -> None:
    bars = from_lows([5, 4, 1, 3, 4, 5])
    result = swings(bars, HOUR)
    assert result["swing_low"].iloc[:4].isna().all()
    assert result["swing_low_new"].iloc[4] == 1
    assert math.isnan(result["swing_low_new"].iloc[5])
    assert result["swing_low"].iloc[5] == 1
    # The swing is bar 2, which opened at 02:00. It was confirmed at bar 4's close.
    seconds = START.timestamp()
    assert result["swing_low_open"].iloc[4] == seconds + 2 * 3600
    assert result["swing_low_confirmed"].iloc[4] == seconds + 5 * 3600


def test_first_of_two_equal_lows_is_the_swing() -> None:
    result = swings(from_lows([5, 4, 1, 1, 4, 5, 6]), HOUR)
    assert list(result["swing_low_new"].dropna().index) == [START + 5 * HOUR]


def test_structure_needs_two_of_each_swing() -> None:
    rising = swings(from_lows([5, 4, 1, 6, 9, 4, 3, 7, 12, 8, 7]), HOUR)
    result = market_structure(rising).iloc[-1]
    assert (rising["swing_low_prev"].iloc[-1], rising["swing_low"].iloc[-1]) == (1, 3)
    assert (rising["swing_high_prev"].iloc[-1], rising["swing_high"].iloc[-1]) == (19, 22)
    assert tuple(result) == (1, 1, 1)
    falling = swings(from_lows([x * -1 + 30 for x in (5, 4, 1, 6, 9, 4, 3, 7, 12, 8, 7)]), HOUR)
    assert tuple(market_structure(falling).iloc[-1]) == (-1, -1, -1)
    assert math.isnan(market_structure(rising)["structure"].iloc[5])


def test_zones_use_the_nearest_confirmed_levels() -> None:
    bars = from_lows([10, 10, 10, 10])
    swing = pd.DataFrame(
        {
            "swing_low_new": [8.0, 14.9, np.nan, np.nan],
            "swing_high_new": [20.0, np.nan, 15.2, np.nan],
        },
        index=bars.index,
    )
    result = zones(bars, swing, pd.Series(2.0, index=bars.index))  # close is 15
    assert list(result["support"]) == [8, 14.9, 14.9, 14.9]
    assert list(result["resistance"]) == [20, 20, 15.2, 15.2]
    # Each zone reaches 0.5 either side, so 14.9 and 15.2 are in each other's.
    assert list(result["support_touches"]) == [1, 1, 2, 2]
    no_atr = zones(bars, swing, pd.Series(np.nan, index=bars.index))
    assert no_atr.isna().all().all()


# --- patterns -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([(10, 11, 8, 9), (8.5, 12, 8, 11)], (1, 0, 0)),
        ([(9, 11, 8, 10), (10.5, 11.5, 7, 8)], (-1, 0, 0)),
        ([(10, 11, 8, 9), (9.8, 10.1, 8.2, 10)], (0, 1, 1)),
        ([(10, 11, 8, 9), (8.3, 10.8, 8.1, 8.5)], (0, -1, 1)),
        ([(10, 11, 8, 9), (9, 9, 9, 9)], (0, 0, 1)),
    ],
)
def test_candlesticks(rows: list, expected: tuple[int, int, int]) -> None:
    result = candlesticks(make_bars(rows))
    assert tuple(result.iloc[1]) == expected
    assert math.isnan(result["engulfing"].iloc[0])


# --- VWAP ---------------------------------------------------------------------


def test_session_vwap_restarts_after_midnight() -> None:
    bars = make_bars([(p, p, p, p, v) for p, v in ((10, 1), (20, 3), (40, 2))], "15min")
    bars.index = [START + 24 * HOUR - M15, START + 24 * HOUR, START + 24 * HOUR + M15]
    assert list(session_vwap(bars)) == [10, 17.5, 40]


def test_anchored_vwap_starts_at_the_anchor_bar() -> None:
    bars = make_bars([(p, p, p, p, v) for p, v in ((10, 1), (20, 3), (40, 2), (50, 2))], "15min")
    second_bar_open = (START + M15).timestamp()
    result = anchored_vwap(bars, pd.Series(second_bar_open, index=bars.index))
    assert math.isnan(result.iloc[0])  # the anchor is later than this bar
    assert list(result.iloc[1:]) == pytest.approx([20, 28, 240 / 7])
    from_start = anchored_vwap(bars, pd.Series(START.timestamp(), index=bars.index))
    assert from_start.iloc[1] == 17.5
    too_early = anchored_vwap(bars, pd.Series(START.timestamp() - 900, index=bars.index))
    assert too_early.isna().all()
    bars.iloc[2] = np.nan
    broken = anchored_vwap(bars, pd.Series(second_bar_open, index=bars.index))
    assert broken.iloc[1] == 20
    assert broken.iloc[2:].isna().all()


# --- funding ------------------------------------------------------------------


def funding_at(
    rates: dict[str, float], times: list[str], gaps: list[tuple[str, str]] = []  # noqa: B006
) -> pd.DataFrame:
    def utc(text: str) -> pd.Timestamp:
        return pd.Timestamp(f"2026-06-{text}", tz="UTC")

    series = pd.Series(list(rates.values()), index=pd.DatetimeIndex([utc(t) for t in rates]))
    history = FundingHistory(series, tuple((utc(a), utc(b)) for a, b in gaps))
    return funding_features(history, pd.DatetimeIndex([utc(t) for t in times]))


@pytest.mark.parametrize("settled", ["01 08:00:00.000", "01 08:00:00.002", "01 08:00:00.026"])
def test_settlement_is_never_known_on_the_hour_itself(settled: str) -> None:
    rates = {"01 00:00": 0.001, "01 04:00": 0.002, settled: 0.003}
    result = funding_at(rates, ["01 08:00", "01 08:15"])["funding_8h"]
    # 4-hour rates are doubled. The old one is still current at 08:00.
    assert list(result) == pytest.approx([0.004, 0.006])


def test_each_rate_uses_its_own_actual_interval() -> None:
    rates = {"01 00:00": 0.1, "01 08:00": 0.001, "01 12:00": 0.001, "01 13:00": 0.001}
    result = funding_at(rates, ["01 08:15", "01 12:15", "01 13:15"])["funding_8h"]
    assert list(result) == pytest.approx([0.001, 0.002, 0.008])


def test_missing_june_settlement_is_never_filled() -> None:
    rates = {
        "23 16:00": 0.001,
        "23 20:00": 0.001,
        "24 00:00:00.005": 0.001,
        "24 08:00:00.005": 0.001,
        "24 12:00": 0.001,
    }
    gap = [("24 00:00:00.006", "24 08:00:00.004")]
    times = ["24 00:15", "24 04:00", "24 04:15", "24 07:45", "24 08:15", "24 11:45", "24 12:15"]
    result = funding_at(rates, times, gap)["funding_8h"]
    available = list(result.notna())
    # 04:15-07:45: overdue. From 08:15 to 12:00: the interval crosses the gap.
    assert available == [True, True, False, False, False, False, True]
    # Overdue doesn't rely on the recorded gap, so it works live too.
    without_record = funding_at(rates, times)["funding_8h"]
    assert list(without_record.notna())[2:4] == [False, False]


def test_first_settlement_and_empty_history_are_unavailable() -> None:
    assert funding_at({"01 00:00": 1.0}, ["01 01:00"]).isna().all().all()
    two = funding_at({"01 00:00": 1.0, "01 04:00": 1.0}, ["01 03:00"])
    assert two["funding_8h"].isna().all()
    assert compute_features(CoinData("A", make_market(1).candles["A"], START + HOUR))["15m"][
        "funding_8h"
    ].isna().all()


def test_funding_rank_needs_90_days_and_excludes_itself_and_ties() -> None:
    settled = pd.date_range(START, periods=300, freq="8h")
    rates = pd.Series(0.0001, index=settled)
    rates.iloc[280] = 0.01
    rates.iloc[285] = -0.01
    history = FundingHistory(rates)

    def at(position: int) -> pd.Series:
        time = pd.DatetimeIndex([settled[position] + HOUR])
        return funding_features(history, time).iloc[0]

    assert math.isnan(at(269)["funding_above"])
    assert not math.isnan(at(270)["funding_above"])
    assert (at(275)["funding_above"], at(275)["funding_below"]) == (0, 0)  # all equal
    assert (at(280)["funding_above"], at(280)["funding_below"]) == (1, 0)
    assert (at(285)["funding_above"], at(285)["funding_below"]) == (0, 1)


# --- open interest ------------------------------------------------------------


def test_fast_oi_changes_match_as_of_exactly() -> None:
    market = make_market(days=8, coins=("A", "B"))
    oi = {symbol: frame.copy() for symbol, frame in market.oi.items()}
    columns = ["amount", "value"]
    oi["A"].loc[oi["A"].index[200:204], columns] *= 0.2  # a fault
    oi["A"] = oi["A"].drop(oi["A"].index[[280, 300, 301, 302]])  # gaps
    oi["B"].loc[oi["B"].index[250] :, columns] *= 1.5  # a new level
    end = market.end.to_pydatetime()
    history = OpenInterestHistory(oi, run_checks(oi, market.candles), end)
    period = pd.Timedelta(hours=4).to_pytimedelta()
    times = pd.date_range(START, market.end, freq="15min")
    seen = set()
    for symbol in ("A", "B", "unknown"):
        changes, statuses = history.changes(symbol, times, period)
        for time, change, status in zip(times, changes, statuses, strict=True):
            snapshot = history.as_of(symbol, time.to_pydatetime())
            assert status == STATUS_CODES[snapshot.status]
            expected = snapshot.change(period)
            assert (math.isnan(change) and expected is None) or change == expected
            seen.add((snapshot.status, expected is None))
    # Every outcome was covered, including trusted OI without a 4-hour change.
    assert seen == {
        ("ok", False),
        ("ok", True),
        ("blocked", True),
        ("unavailable", True),
    }
