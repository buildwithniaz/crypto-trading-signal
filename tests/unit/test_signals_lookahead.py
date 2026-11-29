"""No signal may use later data, and the scanner must match the backtester's signals."""

from dataclasses import replace

import pandas as pd
import pytest
from lookahead import BAR, Market, find_lookahead, make_market

from signalbot.config import load_config
from signalbot.features.library import CoinData, compute_features
from signalbot.regime.classifier import classify
from signalbot.scanner.scan import btc_symbol, scan_coins
from signalbot.setups.base import SetupInput, Strategy, Variant, find_signals
from signalbot.setups.library import STRATEGIES

BTC = "BTC/USDT:USDT"
COIN = "A/USDT:USDT"
CASES = [(s, v) for s in STRATEGIES.values() for v in s.variants]
NAMES = [f"{s.name} {v.name}" for s, v in CASES]


@pytest.fixture(scope="module")
def market() -> Market:
    # Volume that jumps more, and this seed, give even rare variants enough signals.
    return make_market(days=160, coins=(COIN, BTC), seed=4, volume_spread=1.5)


def setup_input(inputs: Market, symbol: str = COIN) -> SetupInput:
    tables = compute_features(inputs.coin(symbol))
    btc = compute_features(inputs.coin(BTC))
    regime = classify(
        tables["4h"], btc["4h"], tables["15m"].index, is_btc=symbol == BTC, block_alt_longs=True
    )
    return SetupInput(tables, regime)


@pytest.fixture(scope="module")
def original(market: Market) -> SetupInput:
    return setup_input(market)


@pytest.mark.parametrize(("strategy", "variant"), CASES, ids=NAMES)
def test_no_signal_uses_later_data(
    strategy: Strategy, variant: Variant, market: Market, original: SetupInput
) -> None:
    signals = find_signals(strategy, variant, original)
    assert len(signals) >= 3, "too few signals for a useful test"
    # Cut off at and around real signals, where a leak would matter most.
    middle = signals.index[len(signals) // 2]
    cutoffs = [middle - BAR, middle, middle + BAR]
    cutoffs = [t for t in cutoffs if t < market.end]

    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        return {"signals": find_signals(strategy, variant, setup_input(inputs))}

    assert find_lookahead(compute, market, cutoffs) == []


def test_a_cheating_signal_is_caught(market: Market, original: SetupInput) -> None:
    strategy = next(iter(STRATEGIES.values()))
    variant = strategy.variants[0]

    def cheat(side, rule):  # noqa: ANN001, ANN202
        # Keeps only signals that go on to make money.
        close = side.price("15m", "close")
        found = strategy.find(side, rule)
        return [f for f in found if f[0] + 8 < len(close) and close[f[0] + 8] > close[f[0]]]

    cheating = replace(strategy, find=cheat)
    cutoffs = list(find_signals(cheating, variant, original).index[:3])

    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        return {"signals": find_signals(cheating, variant, setup_input(inputs))}

    assert find_lookahead(compute, market, cutoffs)


def coins_at(market: Market, t: pd.Timestamp) -> dict[str, CoinData]:
    """What the scanner would have loaded at t."""
    result = {}
    for symbol in market.candles:
        coin = market.coin(symbol)
        rates = coin.funding.rates
        result[symbol] = replace(
            coin,
            end=t,
            candles=coin.candles[coin.candles.index + BAR <= t],
            funding=replace(coin.funding, rates=rates[rates.index <= t]),
        )
    return result


def run_scan(coins: dict[str, CoinData]):
    interest = coins[COIN].open_interest
    return scan_coins(coins, [COIN, BTC], BTC, load_config(), interest, "test")


def test_scanner_matches_the_backtester_signals(market: Market, original: SetupInput) -> None:
    by_time: dict[pd.Timestamp, set[tuple]] = {}
    for symbol, data in ((COIN, original), (BTC, setup_input(market, BTC))):
        for strategy, variant in CASES:
            for t, row in find_signals(strategy, variant, data).iterrows():
                key = (symbol, strategy.name, variant.name, row["price"], row["stop"])
                by_time.setdefault(t, set()).add(key)
    # A signal from every strategy, plus one bar either side of it.
    chosen = []
    for name in STRATEGIES:
        times = sorted(t for t, keys in by_time.items() if any(k[1] == name for k in keys))
        assert times, name
        chosen.append(times[len(times) // 2])
    for t in sorted({time + step * BAR for time in chosen for step in (-1, 0, 1)}):
        if t > market.end:
            continue
        result = run_scan(coins_at(market, t))
        assert result.skipped == {}
        found = {(c.symbol, c.strategy, c.variant, c.price, c.stop) for c in result.candidates}
        assert found == by_time.get(t, set())
        for candidate in result.candidates:
            assert candidate.candles_until == candidate.decision_time == t
            assert candidate.funding_until <= t - pd.Timedelta(minutes=1)
            assert candidate.candles_source and candidate.funding_source
            if candidate.oi_until:
                assert candidate.oi_until <= t - pd.Timedelta(minutes=15)
                assert candidate.oi_source


def signal_time(market: Market, original: SetupInput) -> pd.Timestamp:
    strategy, variant = CASES[0]
    return find_signals(strategy, variant, original).index[0]


def test_blocked_or_missing_oi_does_not_stop_signals(
    market: Market, original: SetupInput
) -> None:
    coins = coins_at(market, signal_time(market, original))
    expected = [(c.symbol, c.variant) for c in run_scan(coins).candidates]
    assert expected
    without = {symbol: replace(coin, open_interest=None) for symbol, coin in coins.items()}
    interest = replace(market, oi={}).coin(COIN).open_interest
    result = scan_coins(without, [COIN, BTC], BTC, load_config(), interest, "test")
    assert [(c.symbol, c.variant) for c in result.candidates] == expected
    assert {c.oi_status for c in result.candidates} == {"unavailable"}


def test_stale_candles_or_funding_mean_no_signal(market: Market, original: SetupInput) -> None:
    coins = coins_at(market, signal_time(market, original))
    coin = coins[COIN]
    old_candles = replace(coin, candles=coin.candles.iloc[:-1])
    assert run_scan(coins | {COIN: old_candles}).skipped == {
        COIN: "the latest candle is missing"
    }
    rates = coin.funding.rates
    old = rates[rates.index < coin.end - pd.Timedelta(hours=9)]
    old_funding = replace(coin, funding=replace(coin.funding, rates=old))
    assert run_scan(coins | {COIN: old_funding}).skipped == {COIN: "funding is old"}
    no_funding = replace(coin, funding=replace(coin.funding, rates=rates.iloc[:0]))
    assert run_scan(coins | {COIN: no_funding}).skipped == {COIN: "no funding data"}


def test_stale_btc_stops_every_signal(market: Market, original: SetupInput) -> None:
    coins = coins_at(market, signal_time(market, original))
    btc = replace(coins[BTC], candles=coins[BTC].candles.iloc[:-1])
    result = run_scan(coins | {BTC: btc})
    assert (result.candidates, list(result.skipped)) == ([], ["all"])


def test_btc_symbol() -> None:
    assert btc_symbol(["ETH/USDT:USDT", BTC]) == BTC
    assert btc_symbol([]) == BTC
