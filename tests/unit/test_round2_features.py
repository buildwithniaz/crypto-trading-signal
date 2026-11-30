"""Round 2's returns and channels, checked by hand. Look-ahead tests cover them too."""

import numpy as np
import pandas as pd
import pytest
from lookahead import BAR, START, make_market

from signalbot.features.indicators import channel, past_return
from signalbot.features.library import FEATURES, CoinData, compute_features


def test_returns_compare_exact_times_and_never_fill_missing_prices() -> None:
    close = pd.Series([100.0, 110.0, np.nan, 121.0, 99.0])
    found = past_return(close, 2)
    assert found.iloc[:3].isna().all()  # no price 2 bars ago, or a missing close now
    assert found.iloc[3] == pytest.approx(0.1)
    assert np.isnan(found.iloc[4])  # the close 2 bars ago is missing


def test_channel_uses_only_previous_bars_and_needs_all_of_them() -> None:
    bars = pd.DataFrame(
        {"high": [5.0, 9, 7, 99, 6, np.nan, 4, 4, 4, 4], "low": [1.0, 3, 2, 0, 4, 3, 3, 2, 3, 1]}
    )
    found = channel(bars, 3)
    assert found["high"].iloc[:3].isna().all()
    # Row 3's own high of 99 isn't included, but it is for the next three rows.
    assert found["high"].iloc[3:6].tolist() == [9, 99, 99]
    assert found["low"].iloc[3:6].tolist() == [1, 0, 0]
    assert found["high"].iloc[6:9].isna().all()
    assert found["high"].iloc[9] == 4


def test_registered_returns_and_channels_use_the_right_lengths() -> None:
    market = make_market(days=45)
    coin = market.coin("A")
    tables = compute_features(coin, {k: FEATURES[k] for k in ("returns", "channels")})
    table, four = tables["15m"], tables["4h"]
    t = START + pd.Timedelta(days=40)
    for days in (7, 30):
        before = table.loc[t - pd.Timedelta(days=days), "close"]
        assert table.loc[t, f"return_{days}d"] == table.loc[t, "close"] / before - 1
    for length in (60, 120):
        previous = four[four.index < t].iloc[-length:]
        assert len(previous) == length
        assert four.loc[t, f"channel_high_{length}"] == previous["high"].max()
        assert four.loc[t, f"channel_low_{length}"] == previous["low"].min()

    # A missing candle can't be replaced by one just before or after it.
    missing = coin.candles.drop(t - pd.Timedelta(days=7) - BAR)
    without = compute_features(
        CoinData("A", missing, coin.end), {"returns": FEATURES["returns"]}
    )["15m"]
    assert np.isnan(without.loc[t, "return_7d"])
    assert without.loc[t, "return_30d"] == table.loc[t, "return_30d"]
    assert without.loc[t + BAR, "return_7d"] == table.loc[t + BAR, "return_7d"]
