"""One simulated trade, followed bar by bar from entry to exit."""

from bisect import bisect_left
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from signalbot.backtest.costs import MAX_SLIPPAGE, fill_slippage
from signalbot.backtest.market import CoinMarket
from signalbot.config import BacktestConfig

# After this many bars without trading, close at the last traded price. This
# waits the full time, because nobody would know in advance that trading stopped.
HALT_BARS = 96
HALT_SLIPPAGE = 3.0
# A trailing stop can only move at 4h boundaries, when a 4h bar closes.
TRAIL_BARS = 16


@dataclass(frozen=True)
class Entry:
    """Decided at `row`, and filled at the open of the next bar."""

    symbol: str
    direction: int
    signal_time: pd.Timestamp
    row: int
    quantity: float
    # Money at risk, set using only what was known at `row`. R uses this, so a
    # bad fill can't make a loss look smaller.
    risk: float
    stop: float
    target_r: float
    time_stop_bars: int
    equity: float
    context: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Trade:
    entry: Entry
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp  # when the exit was known
    exit_row: int  # the position is closed, so its slot is free from this row
    # The result can be used from this row. It's one later for exits at a bar's
    # open, because that fill's slippage needs the whole bar.
    settled_row: int
    exit_reason: str  # stop, target, time, halted or end_of_data
    entry_price: float  # before slippage
    entry_fill: float
    exit_price: float  # before slippage
    exit_fill: float
    target: float
    gross: float  # before all costs
    slippage: float
    fees: float
    entry_fee: float
    funding: float  # negative means paid
    funding_events: tuple[tuple[int, float], ...]
    flags: tuple[str, ...]

    @property
    def net(self) -> float:
        return self.gross - self.slippage - self.fees + self.funding

    @property
    def r(self) -> float:
        return self.net / self.entry.risk

    @property
    def gross_r(self) -> float:
        return self.gross / self.entry.risk

    @property
    def highest_slippage(self) -> float:
        """The worse of its two fills, as a share of price. Only for checking results."""
        return max(
            abs(self.entry_fill / self.entry_price - 1),
            abs(self.exit_fill / self.exit_price - 1),
        )

    def open_value(self, market: CoinMarket, row: int) -> float:
        """Profit so far at a row before the result is settled, after costs so far."""
        price = market.last_close[row]
        if row == self.entry.row or not np.isfinite(price):
            price = self.entry_fill
        moved = self.entry.direction * self.entry.quantity * (price - self.entry_fill)
        paid = sum(amount for event_row, amount in self.funding_events if event_row <= row)
        return float(moved - self.entry_fee + paid)


@dataclass(frozen=True)
class _Exit:
    row: int  # when it's known
    bar: int  # the bar it was filled in
    price: float
    reason: str
    at_open: bool
    flags: tuple[str, ...] = ()


def simulate(
    config: BacktestConfig, market: CoinMarket, entry: Entry, trail: float = 0.0
) -> Trade:
    """Follow the trade to its exit. The caller must not use the result early.

    `trail` is how far a trailing stop follows price. 0 means the stop is fixed.
    It isn't part of `Entry`, so saved results from before it was added still match.
    """
    if not (np.isfinite(trail) and trail >= 0):
        raise ValueError("a trailing distance must be 0 or more")
    side, quantity = entry.direction, entry.quantity
    first_bar = entry.row + 1
    entry_price = float(market.open[first_bar])
    if side * (entry_price - entry.stop) <= 0:
        raise ValueError("the entry price is beyond the stop")
    share = fill_slippage(config, market, first_bar, quantity * entry_price)
    # Slippage always moves the fill away from the stop.
    entry_fill = entry_price * (1 + side * share)
    distance = side * (entry_fill - entry.stop)
    target = entry_fill + side * entry.target_r * distance

    closed = _find_exit(config, market, entry, target, trail)
    maker = closed.reason == "target" and config.targets_use_maker
    if maker:
        share = 0.0
    else:
        share = fill_slippage(config, market, closed.bar, quantity * closed.price)
        if closed.reason in ("halted", "end_of_data"):
            share = min(share * HALT_SLIPPAGE, MAX_SLIPPAGE)
    exit_fill = closed.price * (1 - side * share)

    entry_fee = quantity * entry_fill * config.taker_fee
    exit_fee = quantity * exit_fill * (config.maker_fee if maker else config.taker_fee)
    events, flags = _funding(market, entry, closed)
    return Trade(
        entry=entry,
        entry_time=market.times[entry.row],
        exit_time=market.times[closed.row],
        exit_row=closed.row,
        settled_row=max(closed.row, closed.bar),
        exit_reason=closed.reason,
        entry_price=entry_price,
        entry_fill=entry_fill,
        exit_price=closed.price,
        exit_fill=exit_fill,
        target=target,
        gross=side * quantity * (closed.price - entry_price),
        slippage=quantity * (abs(entry_fill - entry_price) + abs(exit_fill - closed.price)),
        fees=entry_fee + exit_fee,
        entry_fee=entry_fee,
        funding=sum(amount for _, amount in events),
        funding_events=events,
        flags=closed.flags + flags,
    )


def _find_exit(
    config: BacktestConfig, market: CoinMarket, entry: Entry, target: float, trail: float
) -> _Exit:
    side, stop = entry.direction, entry.stop
    time_limit = entry.row + entry.time_stop_bars
    last_bar = entry.row + 1  # the latest bar that traded
    first = market.times[0]
    offset = first.hour * 4 + first.minute // 15  # 15m bars since midnight
    for bar in range(entry.row + 1, len(market.times)):
        if not market.tradable[bar]:
            if bar - last_bar >= HALT_BARS:
                price = float(market.close[last_bar])
                return _Exit(bar, last_bar, price, "halted", False, ("trading stopped",))
            continue
        last_bar = bar
        open_ = float(market.open[bar])
        if bar - 1 >= time_limit:
            return _Exit(bar - 1, bar, open_, "time", True)
        if side * (open_ - stop) <= 0:
            # It opened beyond the stop, so the fill is worse than the stop.
            return _Exit(bar, bar, open_, "stop", True, ("gap past stop",))
        worst = float(market.low[bar] if side > 0 else market.high[bar])
        best = float(market.high[bar] if side > 0 else market.low[bar])
        beyond = side * (best - target)
        hit_target = beyond > 0 if config.targets_use_maker else beyond >= 0
        if side * (worst - stop) <= 0:
            # Nothing smaller than 15m can show which came first.
            both = ("stop and target in one bar",) if beyond >= 0 else ()
            return _Exit(bar, bar, stop, "stop", False, both)
        if hit_target:
            # Never better than the target, even if the bar opened past it.
            return _Exit(bar, bar, target, "target", False)
        if trail and (bar + offset) % TRAIL_BARS == 0:
            # This bar has closed, so the new stop only applies from the next one.
            # It follows the best of these closes, so it never moves back.
            stop = side * max(side * stop, side * float(market.close[bar]) - trail)
    price = float(market.close[last_bar])
    end = len(market.times) - 1
    return _Exit(end, last_bar, price, "end_of_data", False, ("data ended",))


def _funding(
    market: CoinMarket, entry: Entry, closed: _Exit
) -> tuple[tuple[tuple[int, float], ...], tuple[str, ...]]:
    """Payments while the position was open, as (row, amount). Negative means paid.

    If entry or exit is at the settlement itself, charge a cost but never give
    a payment. Nobody can tell which came first.
    """
    start = entry.row
    if closed.reason in ("halted", "end_of_data"):
        held_until, exact = closed.row, False
    elif closed.at_open:
        held_until, exact = closed.bar - 1, True
    else:
        # It was closed during the bar, so it was still open when the bar opened.
        held_until, exact = closed.bar - 1, False

    events: list[tuple[int, float]] = []
    # Events are in time order, so only look at those while it was open.
    first = bisect_left(market.funding, start, key=lambda event: event.row)
    for event in market.funding[first:]:
        if event.row > held_until:
            break
        price = _price_at(market, event.row)
        amount = -entry.direction * event.rate * entry.quantity * price
        at_edge = event.row == start or (exact and event.row == held_until)
        if at_edge:
            amount = min(amount, 0.0)
        events.append((event.row, amount))

    flags: tuple[str, ...] = ()
    for gap_start, gap_end, rate in market.funding_gaps:
        # The missing time isn't certain, so any overlap pays the cautious cost.
        if start < gap_end and held_until > gap_start:
            price = _price_at(market, max(start, gap_start))
            # Charged at the exit. Earlier would reveal that it stays open.
            events.append((closed.row, -rate * entry.quantity * price))
            flags = ("missing funding, cautious cost used",)
    return tuple(sorted(events)), flags


def _price_at(market: CoinMarket, row: int) -> float:
    """The next 15m open, or the latest close if that bar is missing."""
    if row + 1 < len(market.times) and market.tradable[row + 1]:
        return float(market.open[row + 1])
    return float(market.last_close[row])
