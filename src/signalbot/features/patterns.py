"""Candlestick patterns. They're only features, never signals on their own."""

import pandas as pd

PIN_WICK = 0.6  # the long wick's minimum share of the bar's range
PIN_BODY = 0.3  # the body's maximum share


def candlesticks(bars: pd.DataFrame) -> pd.DataFrame:
    """+1 bullish, -1 bearish, 0 neither. Inside bar is 1 or 0."""
    top = bars[["open", "close"]].max(axis=1, skipna=False)
    bottom = bars[["open", "close"]].min(axis=1, skipna=False)
    size = bars["high"] - bars["low"]
    previous = bars.shift(1)
    present = bars["close"].notna()
    both = present & previous["close"].notna()

    up, down = bars["close"] > bars["open"], bars["close"] < bars["open"]
    was_up = previous["close"] > previous["open"]
    was_down = previous["close"] < previous["open"]
    engulfing = pd.Series(0.0, index=bars.index)
    engulfing[
        up & was_down & (bars["open"] <= previous["close"]) & (bars["close"] >= previous["open"])
    ] = 1.0
    engulfing[
        down & was_up & (bars["open"] >= previous["close"]) & (bars["close"] <= previous["open"])
    ] = -1.0

    small_body = (size > 0) & (top - bottom <= PIN_BODY * size)
    pin = pd.Series(0.0, index=bars.index)
    pin[small_body & (bottom - bars["low"] >= PIN_WICK * size)] = 1.0
    pin[small_body & (bars["high"] - top >= PIN_WICK * size)] = -1.0

    inside = (bars["high"] <= previous["high"]) & (bars["low"] >= previous["low"])
    return pd.DataFrame(
        {
            "engulfing": engulfing.where(both),
            "pin_bar": pin.where(present),
            "inside_bar": inside.astype(float).where(both),
        }
    )
