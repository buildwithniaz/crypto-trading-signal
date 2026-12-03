"""Standard indicators. Row t uses only rows up to t."""

import pandas as pd


def ema(values: pd.Series, length: int) -> pd.Series:
    """Starts from the first value. Missing bars give NaN but don't reset it."""
    result = values.ewm(span=length, adjust=False, min_periods=length, ignore_na=True).mean()
    return result.where(values.notna())


def _wilder(values: pd.Series, length: int) -> pd.Series:
    return values.ewm(
        alpha=1 / length, adjust=False, min_periods=length, ignore_na=True
    ).mean()


def rsi(close: pd.Series, length: int = 14) -> pd.Series:
    """Wilder's RSI. A price that hasn't moved gives 50."""
    change = close.diff()
    gain = _wilder(change.clip(lower=0), length)
    loss = _wilder((-change).clip(lower=0), length)
    total = gain + loss
    result = (100 * gain / total).where(total > 0, 50.0)
    return result.where(gain.notna() & close.notna())


def macd(close: pd.Series) -> pd.DataFrame:
    """MACD 12/26/9."""
    line = ema(close, 12) - ema(close, 26)
    signal = ema(line, 9)
    return pd.DataFrame({"macd": line, "macd_signal": signal, "macd_hist": line - signal})


def true_range(bars: pd.DataFrame) -> pd.Series:
    """NaN if this bar or the one before it is missing."""
    previous = bars["close"].shift(1)
    parts = pd.concat(
        [
            bars["high"] - bars["low"],
            (bars["high"] - previous).abs(),
            (bars["low"] - previous).abs(),
        ],
        axis=1,
    )
    return parts.max(axis=1, skipna=False)


def atr(bars: pd.DataFrame, length: int = 14) -> pd.Series:
    """Wilder's ATR."""
    return _wilder(true_range(bars), length).where(bars["close"].notna())


def past_return(close: pd.Series, bars: int) -> pd.Series:
    """The return over exactly this many bars. NaN if either close is missing."""
    return close / close.shift(bars) - 1


def channel(bars: pd.DataFrame, length: int) -> pd.DataFrame:
    """The highest high and lowest low of the previous bars, excluding this one.

    Every one of them is needed.
    """
    return pd.DataFrame(
        {
            "high": bars["high"].shift(1).rolling(length).max(),
            "low": bars["low"].shift(1).rolling(length).min(),
        }
    )


def relative_volume(volume: pd.Series, length: int = 20) -> pd.Series:
    """Volume divided by the average of the previous bars, excluding this one."""
    average = volume.shift(1).rolling(length).mean()
    return (volume / average).where(average > 0)
