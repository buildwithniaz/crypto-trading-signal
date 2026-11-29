"""Regime rules, their order, and no look-ahead."""

import numpy as np
import pandas as pd
import pytest
from lookahead import START, Market, boundary_cutoffs, find_lookahead, make_market

from signalbot.config import load_config
from signalbot.features.library import compute_features
from signalbot.regime.classifier import (
    MIN_VOLATILITY_BARS,
    VOLATILITY_BARS,
    WARMUP_BARS,
    Regime,
    classify,
    own_regime,
)

BARS = 700
LAST = BARS - 1


def table(trend: int = 0) -> pd.DataFrame:
    """A 4h feature table. trend: 1 up, -1 down, 0 range."""
    index = pd.date_range(START + pd.Timedelta("4h"), periods=BARS, freq="4h")
    random = np.random.default_rng(0)
    fast = 100 + trend * 0.01 * np.arange(BARS)
    return pd.DataFrame(
        {
            "close": fast + trend,
            "ema50": fast,
            "ema200": fast - trend,
            "atr14": random.uniform(1.0, 2.0, BARS),
        },
        index=index,
    ).assign(atr14=lambda t: t["atr14"].where(t.index < t.index[LAST], 1.2))


@pytest.mark.parametrize(
    ("trend", "expected"),
    [(1, Regime.TREND_UP), (-1, Regime.TREND_DOWN), (0, Regime.RANGE)],
)
def test_trends_and_range(trend: int, expected: Regime) -> None:
    assert own_regime(table(trend)).iloc[LAST] == expected


@pytest.mark.parametrize("trend", [1, -1])
@pytest.mark.parametrize("broken", ["ema order", "close", "slope"])
def test_a_trend_needs_all_three_conditions(trend: int, broken: str) -> None:
    data = table(trend)
    last = data.index[LAST]
    if broken == "ema order":
        data.loc[last, "ema200"] = data.loc[last, "ema50"]
    elif broken == "close":
        data.loc[last, "close"] = data.loc[last, "ema50"]
    else:
        data.loc[data.index[LAST - 6], "ema50"] = data.loc[last, "ema50"]
    assert own_regime(data).iloc[LAST] == Regime.RANGE


def test_slope_compares_with_exactly_six_bars_earlier() -> None:
    data = table(1)
    data.loc[data.index[LAST - 5], "ema50"] = 1_000
    data.loc[data.index[LAST - 7], "ema50"] = 1_000
    assert own_regime(data).iloc[LAST] == Regime.TREND_UP


@pytest.mark.parametrize("trend", [1, -1, 0])
def test_chaos_comes_before_trends(trend: int) -> None:
    data = table(trend)
    data.loc[data.index[LAST], "atr14"] = 50.0
    assert own_regime(data).iloc[LAST] == Regime.CHAOS


def test_chaos_limit_includes_equal_values_and_only_the_previous_90_days() -> None:
    data = table(0)  # close is always 100
    previous = data["atr14"].iloc[LAST - VOLATILITY_BARS : LAST] / 100
    limit = previous.quantile(0.95)
    last = data.index[LAST]
    data.loc[last, "atr14"] = limit * 100 * (1 + 1e-9)
    assert own_regime(data).iloc[LAST] == Regime.CHAOS
    data.loc[last, "atr14"] = limit * 100 * (1 - 1e-9)
    assert own_regime(data).iloc[LAST] == Regime.RANGE
    # Bars before the window don't matter.
    data.loc[data.index[: LAST - VOLATILITY_BARS], "atr14"] = 0.001
    assert own_regime(data).iloc[LAST] == Regime.RANGE
    # All equal: the value is at the 95th percentile, so it's chaos.
    data["atr14"] = 1.0
    assert own_regime(data).iloc[LAST] == Regime.CHAOS


def test_unknown_comes_first_during_warmup() -> None:
    result = own_regime(table(1))
    assert (result.iloc[: WARMUP_BARS - 1] == Regime.UNKNOWN).all()
    assert (result.iloc[WARMUP_BARS - 1 :] != Regime.UNKNOWN).all()


@pytest.mark.parametrize("column", ["close", "ema50", "ema200", "atr14"])
def test_missing_data_is_unknown(column: str) -> None:
    data = table(1)
    data.loc[data.index[LAST], column] = np.nan
    data.loc[data.index[LAST], "atr14"] *= 100  # would be chaos
    assert own_regime(data).iloc[LAST] == Regime.UNKNOWN


def test_warmup_counts_only_bars_that_exist() -> None:
    data = table(1)
    data.iloc[10:20] = np.nan
    result = own_regime(data)
    assert result.iloc[WARMUP_BARS + 8] == Regime.UNKNOWN
    assert result.iloc[WARMUP_BARS + 9] != Regime.UNKNOWN


def test_too_many_missing_volatility_bars_is_unknown() -> None:
    data = table(0)
    allowed = VOLATILITY_BARS - MIN_VOLATILITY_BARS
    for missing, known in ((allowed, True), (allowed + 1, False)):
        changed = data.copy()
        # The first rows of the window, so other checks still have their data.
        first = LAST - VOLATILITY_BARS
        changed.iloc[first : first + missing, changed.columns.get_loc("atr14")] = np.nan
        assert (own_regime(changed).iloc[LAST] != Regime.UNKNOWN) == known


def at_last(coin: pd.DataFrame, btc: pd.DataFrame, **options) -> pd.Series:
    settings = {"is_btc": False, "block_alt_longs": True} | options
    times = pd.DatetimeIndex([coin.index[LAST]])
    return classify(coin, btc, times, **settings).iloc[0]


def test_btc_chaos_or_missing_data_applies_to_every_coin() -> None:
    chaotic = table(1)
    chaotic.loc[chaotic.index[LAST], "atr14"] = 50.0
    missing = table(1)
    missing.loc[missing.index[LAST], "close"] = np.nan
    assert at_last(table(1), chaotic)["regime"] == Regime.CHAOS
    assert at_last(table(1), missing)["regime"] == Regime.UNKNOWN
    # Unknown still comes first.
    assert at_last(missing, chaotic)["regime"] == Regime.UNKNOWN
    assert at_last(chaotic, missing)["regime"] == Regime.UNKNOWN


def test_btc_trend_does_not_replace_the_coins_own_regime() -> None:
    result = at_last(table(1), table(-1))
    assert (result["regime"], result["btc_regime"]) == (Regime.TREND_UP, Regime.TREND_DOWN)


@pytest.mark.parametrize(
    ("btc_trend", "is_btc", "enabled", "blocked"),
    [
        (-1, False, True, True),
        (-1, False, False, False),  # turned off in the settings
        (-1, True, True, False),  # BTC isn't an altcoin
        (0, False, True, False),
        (1, False, True, False),
    ],
)
def test_alt_longs_are_blocked_only_in_a_btc_downtrend(
    btc_trend: int, is_btc: bool, enabled: bool, blocked: bool
) -> None:
    result = at_last(table(1), table(btc_trend), is_btc=is_btc, block_alt_longs=enabled)
    assert result["longs_blocked"] == blocked


def test_the_block_is_on_by_default() -> None:
    assert load_config().regime.block_alt_longs_in_btc_downtrend is True


def test_regime_changes_exactly_when_the_4h_bar_closes() -> None:
    coin = table(1)
    last = coin.index[LAST]
    coin.loc[last, "atr14"] = 50.0
    bar = pd.Timedelta("15min")
    times = pd.DatetimeIndex([last - bar, last, last + pd.Timedelta("4h") - bar])
    result = classify(coin, table(1), times, is_btc=False, block_alt_longs=True)
    assert list(result["regime"]) == [Regime.TREND_UP, Regime.CHAOS, Regime.CHAOS]
    late = pd.DatetimeIndex([last + pd.Timedelta("4h")])  # its 4h bar is missing
    stale = classify(coin, table(1), late, is_btc=False, block_alt_longs=True)
    assert list(stale["regime"]) == [Regime.UNKNOWN]


def test_regime_uses_no_later_data() -> None:
    market = make_market(days=125, coins=("A", "BTC"), seed=3)

    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        coin = compute_features(inputs.coin("A"))
        btc = compute_features(inputs.coin("BTC"))
        return {
            "regime": classify(
                coin["4h"], btc["4h"], coin["15m"].index, is_btc=False, block_alt_longs=True
            )
        }

    cutoffs = boundary_cutoffs(market, 120)
    seen = set(compute(market)["regime"]["regime"].loc[: cutoffs[-1]])
    assert len(seen - {Regime.UNKNOWN}) >= 2  # so there's something to change
    assert find_lookahead(compute, market, cutoffs) == []
