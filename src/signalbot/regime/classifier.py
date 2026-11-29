"""Market regimes from completed 4h bars. These settings are never optimized."""

from enum import IntEnum

import pandas as pd

from signalbot.features.timeframes import latest_known

WARMUP_BARS = 600  # about 100 days
VOLATILITY_BARS = 540  # 90 days
MIN_VOLATILITY_BARS = 513  # allows up to 5% of them to be missing
CHAOS_QUANTILE = 0.95
SLOPE_BARS = 6  # 24 hours


class Regime(IntEnum):
    UNKNOWN = 0  # required data is missing, so no trades
    CHAOS = 1  # no trades
    TREND_UP = 2
    TREND_DOWN = 3
    RANGE = 4


def own_regime(features: pd.DataFrame) -> pd.Series:
    """One coin's regime at each 4h close, from its 4h feature table."""
    close, atr = features["close"], features["atr14"]
    fast, slow = features["ema50"], features["ema200"]
    earlier = fast.shift(SLOPE_BARS)

    volatility = atr / close
    # Only the previous bars, so a volatile bar can't raise its own limit.
    limit = (
        volatility.rolling(VOLATILITY_BARS, min_periods=MIN_VOLATILITY_BARS)
        .quantile(CHAOS_QUANTILE)
        .shift(1)
    )
    warm = close.notna().cumsum() >= WARMUP_BARS
    known = warm & pd.concat([close, atr, fast, slow, earlier, limit], axis=1).notna().all(axis=1)

    # Later lines win: unknown comes first, then chaos, then trends.
    result = pd.Series(int(Regime.RANGE), index=features.index)
    result[(fast > slow) & (close > fast) & (fast > earlier)] = int(Regime.TREND_UP)
    result[(fast < slow) & (close < fast) & (fast < earlier)] = int(Regime.TREND_DOWN)
    result[volatility >= limit] = int(Regime.CHAOS)
    result[~known] = int(Regime.UNKNOWN)
    return result


def classify(
    coin: pd.DataFrame, btc: pd.DataFrame, times: pd.DatetimeIndex, *, is_btc: bool,
    block_alt_longs: bool,
) -> pd.DataFrame:
    """The regime known at each time, from both coins' 4h feature tables.

    - `regime`: unknown if either coin's is unknown. Otherwise, it's chaos if
      either coin's is chaos, or else the coin's own regime.
    - `btc_regime`: BTC's own regime
    - `longs_blocked`: whether BTC's trend-down blocks longs in this coin
    """
    own = _at(own_regime(coin), times)
    market = _at(own_regime(btc), times)
    regime = own.copy()
    regime[(own == Regime.CHAOS) | (market == Regime.CHAOS)] = int(Regime.CHAOS)
    regime[(own == Regime.UNKNOWN) | (market == Regime.UNKNOWN)] = int(Regime.UNKNOWN)
    blocked = (market == Regime.TREND_DOWN) & (block_alt_longs and not is_btc)
    return pd.DataFrame({"regime": regime, "btc_regime": market, "longs_blocked": blocked})


def _at(regime: pd.Series, times: pd.DatetimeIndex) -> pd.Series:
    """A missing 4h bar gives unknown. An older regime is never used instead."""
    joined = latest_known(regime.to_frame("regime").astype(float), times, "4h")["regime"]
    return joined.fillna(float(Regime.UNKNOWN)).astype(int)
