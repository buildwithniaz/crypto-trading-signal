"""Slippage after missing candles. It used to be 50%, as if it were real slippage."""

import math
from collections.abc import Callable, Iterable

import numpy as np
import pandas as pd
import pytest
from test_backtest import BOTH, DEFAULT, E, Bars, flip, make_table, reasons, run, signal, trade

from signalbot.backtest.costs import MAX_SLIPPAGE, expected_slippage, fill_slippage
from signalbot.backtest.market import CoinMarket, build_market
from signalbot.features.indicators import atr, true_range
from signalbot.marketdata.funding import empty_funding
from signalbot.setups.base import LONG, SHORT

PRICES = ["open", "high", "low", "close"]
BAR_DOLLARS = 100 * 100_000.0  # each normal candle's volume in dollars


def with_missing(
    missing: Iterable[int],
    bars: Bars | None = None,
    direction: int = LONG,
    volume: dict[int, float] | None = None,
) -> pd.DataFrame:
    """Unknown values after a missing candle are the same as in real features."""
    table = make_table(bars, direction, volume)
    rows = list(missing)
    table.iloc[rows] = np.nan
    table["true_range"] = true_range(table)
    return table


def build(table: pd.DataFrame, start: int = 0) -> CoinMarket:
    return build_market("A", table, empty_funding(), table.index[start:])


def by_hand(volatility: float, dollars: float, order: float) -> float:
    """1 bp + 5% of volatility + volatility x sqrt(order / volume)."""
    return 0.0001 + 0.05 * volatility + volatility * math.sqrt(order / dollars)


# --- exits after missing candles -------------------------------------------------


@BOTH
@pytest.mark.parametrize("count", [1, 2, 5, 20])
def test_gap_past_the_stop_after_missing_candles(direction: int, count: int) -> None:
    back = E + 2 + count  # the first candle after the missing ones
    bars: Bars = {back: (97, 97.5, 96, 97)}
    coin = build(with_missing(range(E + 2, back), bars, direction))
    result = trade(coin, direction, DEFAULT)
    assert (result.exit_reason, result.exit_row) == ("stop", back)
    assert result.exit_price == flip(97, direction)

    # The last traded close is 100. That's 4 from this candle's far end, but the
    # candle itself is only 1.5 high.
    close = flip(97, direction)
    typical = flip((97.5 + 96 + 97) / 3, direction)
    order = 10 * close
    share = by_hand(4 / close, min(BAR_DOLLARS, typical * 100_000), order)
    assert share < 0.01
    assert result.exit_fill == pytest.approx(close * (1 - direction * share), rel=1e-12)


@BOTH
@pytest.mark.parametrize("count", [1, 5])
def test_time_exit_after_missing_candles(direction: int, count: int) -> None:
    back = E + 9
    bars: Bars = {back: (100.5, 100.8, 100.2, 100.6)}
    coin = build(with_missing(range(back - count, back), bars, direction))
    result = trade(coin, direction, DEFAULT, time_stop_bars=8)
    assert (result.exit_reason, result.exit_row, result.settled_row) == ("time", E + 8, E + 9)
    # ATR is 1 at a close of 100, which is more than this candle's 0.8 from 100.
    price = flip(100.5, direction)
    typical = flip((100.8 + 100.2 + 100.6) / 3, direction)
    share = by_hand(0.01, min(BAR_DOLLARS, typical * 100_000), 10 * price)
    assert share < 0.002
    assert result.exit_fill == pytest.approx(price * (1 - direction * share), rel=1e-12)


def test_short_that_closes_after_a_five_candle_outage() -> None:
    """Like the WIF trade that lost 15.8R, with 14.6R of it from slippage."""
    back = E + 7
    table = make_table({back: (2.54, 2.56, 2.50, 2.52)})
    table.iloc[:back, :4] = 2.50
    table.iloc[back + 1 :, :4] = 2.52
    table["volume"] = 400_000.0
    table["atr14"] = 0.02
    table.iloc[E + 2 : back] = np.nan
    table["true_range"] = true_range(table)
    result = trade(
        build(table), SHORT, DEFAULT, quantity=1_250.0, risk=50.0, stop=2.54, target_r=2.5
    )
    assert (result.exit_reason, result.exit_row, result.exit_price) == ("stop", back, 2.54)
    # 0.06 from the last traded close of 2.50, and a normal $1,000,000 of volume.
    share = by_hand(0.06 / 2.52, 1_000_000, 1_250 * 2.54)
    assert share == pytest.approx(0.00263, abs=0.00001)
    assert result.exit_fill == pytest.approx(2.54 * (1 + share), rel=1e-12)
    assert result.gross_r == pytest.approx(-1)
    assert -1.4 < result.r < -1.1


# --- which values are used ---------------------------------------------------------


def test_latest_known_values_come_from_just_before_the_missing_candles() -> None:
    table = with_missing([E])
    table.iloc[E - 2, table.columns.get_loc("atr14")] = 9.0  # older, so not used
    table.iloc[E - 1, table.columns.get_loc("atr14")] = 3.0
    coin = build(table)
    assert math.isnan(coin.past_atr[E])
    assert coin.fill_atr[E] == 0.03
    expected = by_hand(0.03, BAR_DOLLARS, 1_000)
    assert fill_slippage(DEFAULT, coin, E + 1, 1_000) == pytest.approx(expected)


def test_history_from_before_the_first_date_is_used() -> None:
    start = E
    fill = start + 3
    bars: Bars = {row: (90,) * 4 for row in range(start)}
    bars[fill] = (100, 101, 100, 100)
    table = with_missing(range(start - 1, fill), bars)
    table["atr14"] = table["atr14"].where(table["close"] != 90, 4.5)
    short = build(table, start)
    assert np.isnan(short.past_atr[:3]).all()
    assert short.fill_atr[2] == 0.05
    # The last traded close was 90, which is 11 from the high.
    assert short.bar_range[3] == pytest.approx(0.11)
    expected = by_hand(0.11, 90 * 100_000, 1_000)
    assert fill_slippage(DEFAULT, short, 3, 1_000) == pytest.approx(expected)
    assert fill_slippage(DEFAULT, build(table), fill, 1_000) == pytest.approx(expected)


def test_conditions_that_were_never_known_keep_the_50_percent_limit() -> None:
    # The coin's first candle, partway through the grid.
    table = with_missing(range(E + 1))
    table.loc[table.index[: E + 14], "atr14"] = np.nan
    coin = build(table)
    assert fill_slippage(DEFAULT, coin, E + 1, 1_000) == MAX_SLIPPAGE
    # Missing a candle again before ATR is ever known, with known volume.
    early = with_missing([E])
    early.loc[early.index[: E + 14], "atr14"] = np.nan
    coin = build(early)
    assert coin.fill_volume[E] == BAR_DOLLARS
    assert fill_slippage(DEFAULT, coin, E + 1, 1_000) == MAX_SLIPPAGE
    # Without any volume, either before or in the candle.
    dead = build(make_table(volume=dict.fromkeys(range(E + 2), 0.0)))
    assert fill_slippage(DEFAULT, dead, E + 1, 1_000) == MAX_SLIPPAGE
    with pytest.raises(ValueError, match="earlier row"):
        fill_slippage(DEFAULT, coin, 0, 1_000)


def test_only_one_unknown_value() -> None:
    def changed(column: str, row: int, value: float, bars: Bars | None = None) -> CoinMarket:
        table = make_table(bars)
        table.iloc[row, table.columns.get_loc(column)] = value
        return build(table)

    # Only ATR is unknown. Its last known value is worse than the candle's range.
    atr_only = changed("atr14", E, np.nan)
    assert math.isnan(atr_only.past_atr[E])
    normal = by_hand(0.01, BAR_DOLLARS, 1_000)
    assert fill_slippage(DEFAULT, atr_only, E + 1, 1_000) == pytest.approx(normal)

    # Only the range is unknown, so use the candle's 2 from the last close of 100.
    range_only = changed("true_range", E + 1, np.nan, {E + 1: (102, 102, 101, 102)})
    share = by_hand(2 / 102, BAR_DOLLARS, 1_000)
    assert fill_slippage(DEFAULT, range_only, E + 1, 1_000) == pytest.approx(share)

    # Only volume is unknown: the last 24 hours have too few candles. Older
    # volume was 1,000 coins, which is worse than the fill candle's 100,000.
    table = make_table(volume=dict.fromkeys(range(101), 1_000.0))
    table.loc[table.index[101:E], "volume"] = np.nan
    volume_only = build(table)
    assert math.isnan(volume_only.past_volume[E])
    assert volume_only.fill_volume[E] == 100_000
    share = by_hand(0.01, 100_000, 1_000)
    assert fill_slippage(DEFAULT, volume_only, E + 1, 1_000) == pytest.approx(share)


def test_a_known_true_range_is_never_changed() -> None:
    # 0.5 doesn't match the prices, so recalculating it would give 10.
    table = make_table({E + 1: (100, 110, 100, 100)})
    table.iloc[E + 1, table.columns.get_loc("true_range")] = 0.5
    assert build(table).bar_range[E + 1] == 0.005


def test_last_traded_close_ignores_candles_without_volume() -> None:
    bars: Bars = {E - 1: (90, 90, 90, 90), E + 1: (100, 101, 100, 100)}
    coin = build(with_missing([E], bars, volume={E - 1: 0.0}))
    # 1 from the last traded close of 100, not 11 from the untraded 90.
    assert coin.bar_range[E + 1] == pytest.approx(0.01)
    # Without an earlier traded close, use only high - low.
    nothing = dict.fromkeys(range(E), 0.0)
    bars = {E + 1: (80, 83, 80, 80)}
    coin = build(with_missing([E], bars, volume=nothing))
    assert coin.bar_range[E + 1] == pytest.approx(3 / 80)


def test_stress_still_multiplies_and_is_still_limited() -> None:
    coin = build(with_missing([E]))
    normal = fill_slippage(DEFAULT, coin, E + 1, 1_000)
    for multiple, expected in ((3.0, 3 * normal), (1e6, MAX_SLIPPAGE)):
        config = DEFAULT.model_copy(update={"slippage_multiplier": multiple})
        assert fill_slippage(config, coin, E + 1, 1_000) == pytest.approx(expected)


# --- decisions -------------------------------------------------------------------


@BOTH
def test_entries_are_still_refused_if_conditions_are_unknown(direction: int) -> None:
    coin = build(with_missing([E]))
    assert expected_slippage(DEFAULT, coin, E, 1_000) == MAX_SLIPPAGE
    result = run({"A": signal([E], direction)}, {"A": coin}, DEFAULT)
    assert (result.trades, reasons(result)) == ((), ["stop too close or too far"])
    # Even if the stop and cost rules would allow it, use the actual condition.
    assert math.isnan(coin.past_atr[E])
    assert not math.isnan(coin.past_atr[E + 1])


def test_entries_are_still_refused_if_volume_is_unknown() -> None:
    table = make_table()
    table.loc[table.index[101:E], "volume"] = np.nan
    coin = build(table)
    assert math.isnan(coin.past_volume[E])
    assert coin.fill_volume[E] > 0
    assert reasons(run({"A": signal([E])}, {"A": coin}, DEFAULT)) == ["order too small"]


# --- later data --------------------------------------------------------------------


def random_table(seed: int = 3) -> pd.DataFrame:
    random = np.random.default_rng(seed)
    table = make_table()
    close = 100 * np.exp(np.cumsum(random.normal(0, 0.004, len(table))))
    table["open"] = np.concatenate([[100.0], close[:-1]])
    table["close"] = close
    table["high"] = table[["open", "close"]].max(axis=1) * 1.002
    table["low"] = table[["open", "close"]].min(axis=1) * 0.998
    table["volume"] = random.lognormal(9, 1, len(table))
    table.iloc[random.choice(np.arange(60, len(table) - 1), 60, replace=False)] = np.nan
    return with_features(table)


def with_features(table: pd.DataFrame) -> pd.DataFrame:
    return table.assign(true_range=true_range(table), atr14=atr(table))


def fills_changed_by_later_data(make: Callable[[pd.DataFrame], CoinMarket]) -> list[int]:
    """Bars whose fill changes when every later candle changes.

    The fill candle's own ATR changes too. Its range and volume can affect the
    fill, but its ATR must come from before the fill.
    """
    table = random_table()
    original = make(table)
    found = []
    for bar in range(80, len(table) - 1, 3):
        if not original.tradable[bar]:
            continue
        copy = table.copy()
        later = copy.index[bar + 1 :]
        copy.loc[later, PRICES] *= 7.0
        copy.loc[later, "volume"] = 5.0
        copy = with_features(copy)
        copy.loc[copy.index[bar:], "atr14"] *= 50.0
        share = fill_slippage(DEFAULT, make(copy), bar, 1_000)
        if share != fill_slippage(DEFAULT, original, bar, 1_000):
            found.append(bar)
    return found


def test_later_data_never_changes_a_fill() -> None:
    coin = build(random_table())
    after_missing = np.isnan(coin.past_atr[:-1]) & coin.tradable[1:]
    assert after_missing.sum() >= 20
    assert fills_changed_by_later_data(build) == []


def test_filling_backwards_would_be_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    from signalbot.backtest import market

    def backwards(values: pd.Series, times: pd.DatetimeIndex) -> np.ndarray:
        return values.bfill().reindex(times, method="bfill").to_numpy(float)

    monkeypatch.setattr(market, "_latest", backwards)
    assert fills_changed_by_later_data(build)
