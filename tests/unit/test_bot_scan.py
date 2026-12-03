"""The bot's low-memory scan finds exactly what the normal scanner finds.

Uses a small amount of made-up data, and no database.
"""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from lookahead import BAR, Market, make_market

from signalbot.backtest.market import build_market
from signalbot.config import load_config
from signalbot.features.library import CoinData, compute_features
from signalbot.marketdata.funding import FundingHistory, empty_funding
from signalbot.regime.classifier import Regime, classify, own_regime
from signalbot.scanner.market_view import EXTREME, market_view
from signalbot.scanner.scan import Candidate, scan_coins, scan_one_by_one
from signalbot.setups.base import SetupInput, find_signals
from signalbot.setups.library import STRATEGIES

BTC, COIN = "BTC/USDT:USDT", "A/USDT:USDT"
CONFIG = load_config()
# The first variant of each strategy, as the bot used before live observation.
VARIANTS = {name: item.variants[0].name for name, item in STRATEGIES.items()}


@pytest.fixture(scope="module")
def market() -> Market:
    return make_market(days=130, coins=(COIN, BTC), seed=4, volume_spread=1.5)


def coin_at(market: Market, symbol: str, t: pd.Timestamp, **changes: object) -> CoinData:
    candles = market.candles[symbol]
    rates = market.funding[symbol]
    data = CoinData(
        symbol,
        candles[candles.index + BAR <= t],
        t,
        FundingHistory(rates[rates.index <= t]),
    )
    return replace(data, **changes)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def times(market: Market) -> list[pd.Timestamp]:
    """Times with a signal from the bot's variants, and one without."""
    coin, btc = (coin_at(market, symbol, market.end) for symbol in (COIN, BTC))
    tables, btc_table = compute_features(coin), compute_features(btc)["4h"]
    regime = classify(
        tables["4h"], btc_table, tables["15m"].index, is_btc=False, block_alt_longs=True
    )
    found: list[pd.Timestamp] = []
    for strategy in STRATEGIES.values():
        for variant in strategy.variants:
            if VARIANTS[strategy.name] == variant.name:
                signals = find_signals(strategy, variant, SetupInput(tables, regime))
                found += list(signals.index[-1:])
    assert len(found) >= 3
    return [*found[:4], found[0] + BAR]


def comparable(item: Candidate) -> Candidate:
    """Everything except open interest, which the bot doesn't use."""
    return replace(item, oi_status="", oi_until=None, oi_source=None)


def test_both_scans_find_exactly_the_same_signals(
    market: Market, times: list[pd.Timestamp]
) -> None:
    total = 0
    interest = market.coin(COIN).open_interest
    assert interest is not None
    for t in times:
        coins = {symbol: coin_at(market, symbol, t) for symbol in (COIN, BTC)}
        normal = scan_coins(coins, [COIN, BTC], BTC, CONFIG, interest, "test")
        loaded: list[str] = []

        def load(symbol: str, at: pd.Timestamp = t, seen: list[str] = loaded) -> CoinData:
            seen.append(symbol)
            return coin_at(market, symbol, at)

        low = scan_one_by_one(load, [COIN, BTC], BTC, CONFIG, "test", VARIANTS)
        expected = [
            comparable(item)
            for item in normal.candidates
            if VARIANTS[item.strategy] == item.variant
        ]
        assert [comparable(item) for item in low.candidates] == expected
        assert low.skipped == normal.skipped == {}
        assert low.decision_time == normal.decision_time == t
        assert all(item.oi_status == "not used" for item in low.candidates)
        assert loaded == [BTC, COIN, BTC]
        total += len(expected)
    assert total >= 3


def test_cost_inputs_match_the_backtest(market: Market, times: list[pd.Timestamp]) -> None:
    from signalbot.scanner.scan import _conditions

    table = compute_features(coin_at(market, COIN, market.end))["15m"]
    built = build_market(COIN, table, empty_funding(), table.index)
    for t in times:
        row = table.index.get_loc(t)
        atr, volume = _conditions(table, t)
        assert atr == pytest.approx(built.past_atr[row], rel=1e-12)
        assert volume == pytest.approx(built.past_volume[row], rel=1e-12)
    early = table.index[20]  # not enough history for either
    assert _conditions(table, early)[1] is None
    assert np.isnan(built.past_volume[20])


def test_stale_data_stops_the_low_memory_scan(
    market: Market, times: list[pd.Timestamp]
) -> None:
    t = times[0]
    old = market.candles[COIN]
    old = old[old.index + BAR < t]
    stale = {
        COIN: coin_at(market, COIN, t, candles=old),
        BTC: coin_at(market, BTC, t),
    }
    result = scan_one_by_one(stale.__getitem__, [COIN], BTC, CONFIG, "test", VARIANTS)
    assert result.skipped == {COIN: "the latest candle is missing"}
    assert result.candidates == []

    no_btc = {BTC: coin_at(market, BTC, t, funding=empty_funding())}
    result = scan_one_by_one(no_btc.__getitem__, [COIN], BTC, CONFIG, "test", VARIANTS)
    assert result.skipped == {"all": "BTC: no funding data"}


def test_strategies_without_a_chosen_variant_are_not_scanned(
    market: Market, times: list[pd.Timestamp]
) -> None:
    def load(symbol: str) -> CoinData:
        return coin_at(market, symbol, times[0])

    assert scan_one_by_one(load, [COIN], BTC, CONFIG, "test", {}).candidates == []


def test_the_chosen_variants_are_the_first_of_each_strategy() -> None:
    first = {name: item.variants[0].name for name, item in STRATEGIES.items()}
    assert VARIANTS == first


# --- the daily summary's market view -----------------------------------------


def rates(t: pd.Timestamp, latest: float, *, age_hours: int = 2) -> FundingHistory:
    """100 days of 8-hour funding. Earlier rates rise from 0.0001 to 0.0299."""
    end = t - pd.Timedelta(hours=age_hours)
    index = pd.date_range(end=end, periods=300, freq="8h")
    values = np.arange(1, 301) * 1e-4
    values[-1] = latest
    return FundingHistory(pd.Series(values, index=index))


def test_the_market_view_uses_each_coins_own_90_days(market: Market) -> None:
    t = market.end
    btc = coin_at(market, BTC, t)
    funding = {
        "HIGH": rates(t, 1.0),
        "LOW": rates(t, -1.0),
        "MIDDLE": rates(t, 0.0165),
        "OLD": rates(t, 1.0, age_hours=20),
        "NONE": empty_funding(),
    }
    as_of = t.to_pydatetime()
    view = market_view(btc, funding, list(funding), as_of, True, "test")
    assert [(item.symbol, item.rate, item.share) for item in view.highest] == [
        ("HIGH", 1.0, 1.0)
    ]
    assert [item.symbol for item in view.lowest] == ["LOW"]
    assert view.lowest[0].share >= EXTREME
    assert view.highest[0].settled == (t - pd.Timedelta(hours=2)).to_pydatetime()
    # Overdue funding is never shown as if it were current.
    assert view.no_funding == ["OLD", "NONE"]
    assert view.watchlist == list(funding)

    expected = Regime(int(own_regime(compute_features(btc)["4h"]).iloc[-1]))
    assert view.btc_regime == expected.name
    assert view.btc_until == t.floor("4h").to_pydatetime()


def test_the_market_view_never_uses_an_old_btc_regime(market: Market) -> None:
    t = market.end
    old = market.candles[BTC].iloc[:-1]
    view = market_view(
        coin_at(market, BTC, t, candles=old), {}, [], t.to_pydatetime(), True, "test"
    )
    assert view.btc_regime is None
    assert view.btc_until is None
