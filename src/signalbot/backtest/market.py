"""Prices, trading conditions and funding for simulated fills.

Every coin uses the same 15m time grid. Row r is time r: the bar in row r has
just closed, and the bar in row r + 1 is about to open. At time r, a decision
may use row r and earlier, plus the opening price of row r + 1.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from signalbot.features.timeframes import BAR
from signalbot.marketdata.funding import FundingHistory

VOLUME_BARS = 96  # 24 hours
MIN_VOLUME_BARS = 48


@dataclass(frozen=True)
class FundingEvent:
    row: int
    rate: float


@dataclass(frozen=True)
class CoinMarket:
    symbol: str
    times: pd.DatetimeIndex
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    last_close: np.ndarray  # the latest traded close, for valuing open positions
    tradable: np.ndarray  # the bar exists and has volume
    dollar_volume: np.ndarray
    bar_range: np.ndarray  # the bar's true range / close
    # Known at each row, so safe to use in decisions:
    past_atr: np.ndarray  # 15m ATR / close
    past_volume: np.ndarray  # median dollar volume per bar over 24 hours
    funding: tuple[FundingEvent, ...]
    # Rows from the settlement before each missing one to the settlement after,
    # and the larger absolute rate of those two.
    funding_gaps: tuple[tuple[int, int, float], ...]


def build_market(
    symbol: str, table: pd.DataFrame, funding: FundingHistory, times: pd.DatetimeIndex
) -> CoinMarket:
    """`table` is the coin's 15m feature table. `times` is the shared grid."""
    if len(times) > 1 and (times[1:] - times[:-1] != BAR).any():
        raise ValueError("the grid must have a row for every 15 minutes")
    bars = table.reindex(times)
    close = bars["close"]
    typical = (bars["high"] + bars["low"] + close) / 3
    dollar_volume = typical * bars["volume"]
    tradable = close.notna() & (bars["volume"] > 0)
    # Use the whole table, so the first rows also have 24 hours behind them.
    full = (table["high"] + table["low"] + table["close"]) / 3 * table["volume"]
    past_volume = full.rolling(VOLUME_BARS, min_periods=MIN_VOLUME_BARS).median().reindex(times)

    return CoinMarket(
        symbol=symbol,
        times=times,
        open=bars["open"].to_numpy(float),
        high=bars["high"].to_numpy(float),
        low=bars["low"].to_numpy(float),
        close=close.to_numpy(float),
        last_close=close.where(tradable).ffill().to_numpy(float),
        tradable=tradable.to_numpy(bool),
        dollar_volume=dollar_volume.to_numpy(float),
        bar_range=(bars["true_range"] / close).to_numpy(float),
        past_atr=(bars["atr14"] / close).to_numpy(float),
        past_volume=past_volume.to_numpy(float),
        funding=_funding_events(funding, times),
        funding_gaps=_funding_gaps(funding, times),
    )


def _row(times: pd.DatetimeIndex, moment: pd.Timestamp) -> int:
    """A settlement's row, ignoring the few milliseconds it can be late."""
    return int(times.searchsorted(moment.round("1min")))


def _funding_events(
    funding: FundingHistory, times: pd.DatetimeIndex
) -> tuple[FundingEvent, ...]:
    if not len(times):
        return ()
    events = []
    for moment, rate in funding.rates.items():
        if times[0] <= moment.round("1min") <= times[-1]:
            events.append(FundingEvent(_row(times, moment), float(rate)))
    return tuple(events)


def _funding_gaps(
    funding: FundingHistory, times: pd.DatetimeIndex
) -> tuple[tuple[int, int, float], ...]:
    gaps = []
    rates = funding.rates
    for start, end in funding.gaps:
        before, after = rates[rates.index <= start], rates[rates.index >= end]
        nearby = [*before.iloc[-1:].abs(), *after.iloc[:1].abs()]
        if nearby and len(times) and start <= times[-1] and end >= times[0]:
            gaps.append((_row(times, start), _row(times, end), float(max(nearby))))
    return tuple(gaps)
