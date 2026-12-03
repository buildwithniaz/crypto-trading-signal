"""Portfolio backtest. Processes events in time order.

At each time: exits from the bar that just closed and time exits come first,
then new entries. A trade's result isn't used before its settled row.
Entries at the same time all use the same equity, because their fills
aren't known yet.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signalbot.backtest.costs import expected_slippage
from signalbot.backtest.market import CoinMarket
from signalbot.backtest.trade import Entry, Trade, simulate
from signalbot.config import BacktestConfig
from signalbot.features.timeframes import BAR
from signalbot.setups.base import CONTEXT, planned_stop_is_valid, stop_is_valid

SAVED = ("regime", "btc_regime", *CONTEXT)


@dataclass(frozen=True)
class Skipped:
    time: pd.Timestamp  # the planned entry time
    symbol: str
    reason: str


@dataclass(frozen=True)
class BacktestResult:
    trades: tuple[Trade, ...]
    skipped: tuple[Skipped, ...]
    equity: pd.Series  # at each 15m close, including open positions


@dataclass(frozen=True)
class RunOptions:
    target_r: float
    time_stop: pd.Timedelta
    entry_start: pd.Timestamp
    # No entries at or after this time. This leaves enough time for trades to finish.
    entry_end: pd.Timestamp
    entry_delay_bars: int = 0
    # False ignores portfolio limits and sizes every trade from the starting equity.
    portfolio: bool = True
    # False returns an empty equity curve. This saves time when only trades matter.
    curve: bool = True


def run_backtest(
    signals: Mapping[str, pd.DataFrame],
    markets: Mapping[str, CoinMarket],
    config: BacktestConfig,
    options: RunOptions,
) -> BacktestResult:
    """`signals` has one table per coin, from `find_signals`.

    Optional columns set each signal's own exits. Walk-forward testing needs
    this, because each fold can use a different variant:

    - `target_r`: its target. Infinity means no target.
    - `stop_atr`: its planned stop distance, which replaces the usual limits
    - `hold_bars`: its time limit, in 15m bars
    - `trail_atr`: how far a trailing stop follows price. 0 means a fixed stop.
    """
    if not markets:
        raise ValueError("no coins to test")
    times = next(iter(markets.values())).times
    if any(not market.times.equals(times) for market in markets.values()):
        raise ValueError("every coin must use the same times")

    # Plain dicts are much faster here than a pandas row for each signal.
    planned: dict[int, list[tuple[str, pd.Timestamp, dict[str, float]]]] = {}
    for symbol, table in signals.items():
        if table.empty:
            continue
        entry_times = table.index + options.entry_delay_bars * BAR
        rows = times.get_indexer(entry_times)
        wanted = (
            (entry_times >= options.entry_start)
            & (entry_times < options.entry_end)
            & (rows >= 0)
        )
        records = table.to_dict("records")
        for number in np.flatnonzero(wanted):
            planned.setdefault(int(rows[number]), []).append(
                (symbol, table.index[number], records[number])
            )

    cash = config.starting_equity
    open_trades: list[Trade] = []  # these count towards the limits
    unsettled: list[Trade] = []  # these results can't be used yet
    trades: list[Trade] = []
    skipped: list[Skipped] = []
    for row in sorted(planned):
        open_trades = [t for t in open_trades if t.exit_row > row]
        cash += sum(t.net for t in unsettled if t.settled_row <= row)
        unsettled = [t for t in unsettled if t.settled_row > row]
        equity = config.starting_equity
        if options.portfolio:
            equity = cash + sum(
                t.open_value(markets[t.entry.symbol], row) for t in unsettled
            )
        # If there isn't room for every signal, use the highest past volume first.
        ordered = sorted(
            planned[row], key=lambda item: (-_volume(markets[item[0]], row), item[0])
        )
        for symbol, signal_time, signal in ordered:
            outcome = try_entry(
                config, options, markets[symbol], signal_time, signal, row, equity, open_trades
            )
            if isinstance(outcome, str):
                skipped.append(Skipped(times[row], symbol, outcome))
                continue
            trades.append(outcome)
            if options.portfolio:
                open_trades.append(outcome)
                unsettled.append(outcome)
    curve = pd.Series(dtype=float)
    if options.curve:
        curve = equity_curve(trades, markets, times, config)
    return BacktestResult(tuple(trades), tuple(skipped), curve)


def _volume(market: CoinMarket, row: int) -> float:
    value = float(market.past_volume[row])
    return value if math.isfinite(value) else 0.0


def try_entry(
    config: BacktestConfig,
    options: RunOptions,
    market: CoinMarket,
    signal_time: pd.Timestamp,
    signal: dict[str, float],
    row: int,
    equity: float,
    open_trades: list[Trade],
) -> Trade | str:
    """The trade, or why it was skipped.

    The decision uses only data up to `row` and the next bar's open. The fill's
    slippage also uses that bar's conditions, but only to set the price.
    """
    direction, stop, atr = int(signal["direction"]), float(signal["stop"]), float(signal["atr"])
    if row + 1 >= len(market.times) or not market.tradable[row + 1]:
        return "no trading at entry"
    price = float(market.open[row + 1])
    if direction * (price - stop) <= 0:
        return "opened beyond the stop"
    if equity <= 0:
        return "no equity left"
    if options.portfolio:
        if any(t.entry.symbol == market.symbol for t in open_trades):
            return "already in this coin"
        if len(open_trades) >= config.max_positions:
            return "too many positions"
        same = sum(t.entry.direction == direction for t in open_trades)
        if same >= config.max_same_direction:
            return "too many positions in this direction"

    risk = equity * config.risk_per_trade
    largest = min(
        equity * config.max_position_equity, _volume(market, row) * config.max_volume_share
    )
    order_value = min(risk / (direction * (price - stop)) * price, largest)
    if order_value < config.min_order_value:
        return "order too small"
    expected = expected_slippage(config, market, row, order_value)
    likely_fill = price * (1 + direction * expected)
    distance = direction * (likely_fill - stop)
    if "stop_atr" in signal:
        planned = float(signal["stop_atr"])
        stop_allowed = planned_stop_is_valid(likely_fill, stop, atr, planned, direction)
    else:
        stop_allowed = stop_is_valid(likely_fill, stop, atr, direction)
    if not stop_allowed:
        return "stop too close or too far"
    cost = 2 * (expected + config.taker_fee) * price
    if cost > config.max_cost_r * distance:
        return "costs too high"
    quantity = min(risk / distance, largest / likely_fill)
    if quantity * price < config.min_order_value:
        return "order too small"
    if options.portfolio:
        open_risk = sum(t.entry.risk for t in open_trades) + quantity * distance
        if open_risk > equity * config.max_open_risk * (1 + 1e-9):
            return "too much open risk"

    entry = Entry(
        symbol=market.symbol,
        direction=direction,
        signal_time=signal_time,
        row=row,
        quantity=quantity,
        risk=quantity * distance,
        stop=stop,
        target_r=float(signal.get("target_r", options.target_r)),
        time_stop_bars=int(signal.get("hold_bars", options.time_stop / BAR)),
        equity=equity,
        context={name: float(signal[name]) for name in SAVED if name in signal},
    )
    return simulate(config, market, entry, float(signal.get("trail_atr", 0.0)) * atr)


def equity_curve(
    trades: list[Trade],
    markets: Mapping[str, CoinMarket],
    times: pd.DatetimeIndex,
    config: BacktestConfig,
) -> pd.Series:
    """Starting equity plus every trade's value, at each 15m close."""
    values = np.full(len(times), config.starting_equity)
    for trade in trades:
        market = markets[trade.entry.symbol]
        for row in range(trade.entry.row, trade.settled_row):
            values[row] += trade.open_value(market, row)
        values[trade.settled_row :] += trade.net
    return pd.Series(values, index=times)
