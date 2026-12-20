"""The live H3 and H3-fast scan finds exactly what round 2's signal code finds.

Uses a small amount of made-up data, and no database.
"""

from dataclasses import replace

import pandas as pd
import pytest
from lookahead import BAR, Market, make_market

from signalbot.config import load_config
from signalbot.features.library import CoinData, compute_features
from signalbot.marketdata.funding import FundingHistory
from signalbot.regime.classifier import classify
from signalbot.scanner.live_scan import is_4h_close, scan_trends, with_channel
from signalbot.scanner.live_strategies import H3, H3_FAST, LiveStrategy
from signalbot.setups.base import SetupInput, find_signals

BTC, COIN = "BTC/USDT:USDT", "A/USDT:USDT"
CONFIG = load_config()


@pytest.fixture(scope="module")
def market() -> Market:
    return make_market(days=140, coins=(COIN, BTC), seed=7, volume_spread=1.5)


def coin_at(market: Market, symbol: str, t: pd.Timestamp) -> CoinData:
    candles = market.candles[symbol]
    rates = market.funding[symbol]
    return CoinData(
        symbol, candles[candles.index + BAR <= t], t, FundingHistory(rates[rates.index <= t])
    )


@pytest.fixture(scope="module")
def expected(market: Market) -> dict[str, pd.DataFrame]:
    """Round 2's own signals for each strategy, using all the data."""
    coin, btc = (coin_at(market, symbol, market.end) for symbol in (COIN, BTC))
    tables = dict(compute_features(coin))
    tables["4h"] = with_channel(tables["4h"], 30)
    regime = classify(
        tables["4h"], compute_features(btc)["4h"], tables["15m"].index,
        is_btc=False, block_alt_longs=True,
    )
    data = SetupInput(tables, regime)
    return {item.name: find_signals(item.strategy, item.variant, data) for item in (H3, H3_FAST)}


def test_the_extra_channel_is_round_2s_calculation(market: Market) -> None:
    table = compute_features(coin_at(market, COIN, market.end))["4h"]
    added = with_channel(table, 60)
    assert added is table  # 60 is already a feature, so nothing is added
    fast = with_channel(table, 30)
    assert fast["channel_high_30"].iloc[40] == table["high"].iloc[10:40].max()
    assert fast["channel_low_30"].iloc[40] == table["low"].iloc[10:40].min()


def test_signals_match_round_2s_code_and_respect_ranks(
    market: Market, expected: dict[str, pd.DataFrame]
) -> None:
    times = sorted({t for found in expected.values() for t in found.index[-2:]})
    assert expected["H3"].shape[0] >= 1 and expected["H3-fast"].shape[0] >= 1
    total = 0
    for t in times:
        assert is_4h_close(t)

        def load(symbol: str, at: pd.Timestamp = t) -> CoinData:
            return coin_at(market, symbol, at)

        for rank, allowed in ((5, {"H3", "H3-fast"}), (15, {"H3-fast"}), (25, set()), (None, set())):
            result = scan_trends(load, [(BTC, 1), (COIN, rank)], BTC, CONFIG, "test")
            found = {
                (c.strategy, c.direction, c.price, c.stop, c.atr)
                for c in result.candidates
                if c.symbol == COIN
            }
            wanted = {
                (name, "long" if row["direction"] > 0 else "short", row["price"], row["stop"], row["atr"])
                for name, signals in expected.items()
                if name in allowed and t in signals.index
                for row in [signals.loc[t]]
            }
            assert found == wanted, (t, rank)
            total += len(found)
            for item in result.candidates:
                assert item.target_r is None
                assert item.time_limit == pd.Timedelta(days=20)
                assert item.timeframe == "4h"
                assert item.decision_time == t.to_pydatetime()
    assert total >= 2


def test_nothing_is_scanned_between_4h_closes(market: Market, expected: dict) -> None:
    t = expected["H3-fast"].index[-1] + BAR
    assert not is_4h_close(t)
    calls: list[str] = []

    def load(symbol: str) -> CoinData:
        calls.append(symbol)
        return coin_at(market, symbol, t)

    result = scan_trends(load, [(BTC, 1), (COIN, 2)], BTC, CONFIG, "test")
    assert result.candidates == [] and result.skipped == {}
    assert calls == [BTC]


def test_stale_btc_stops_the_scan(market: Market, expected: dict) -> None:
    t = expected["H3"].index[-1]

    def load(symbol: str) -> CoinData:
        coin = coin_at(market, symbol, t)
        return replace(coin, candles=coin.candles.iloc[:-1]) if symbol == BTC else coin

    result = scan_trends(load, [(BTC, 1), (COIN, 2)], BTC, CONFIG, "test")
    assert result.skipped == {"all": "BTC: the latest candle is missing"}


def test_only_chosen_strategies_are_scanned(market: Market, expected: dict) -> None:
    t = expected["H3"].index[-1]

    def load(symbol: str) -> CoinData:
        return coin_at(market, symbol, t)

    only: dict[str, LiveStrategy] = {"H3-fast": H3_FAST}
    result = scan_trends(load, [(BTC, 1), (COIN, 2)], BTC, CONFIG, "test", only)
    assert {c.strategy for c in result.candidates} <= {"H3-fast"}
    assert scan_trends(load, [(BTC, 1), (COIN, 2)], BTC, CONFIG, "test", {}).candidates == []
