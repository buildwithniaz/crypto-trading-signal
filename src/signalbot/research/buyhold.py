"""Buy-and-hold baselines, with the same fees, slippage and funding."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from signalbot.backtest.costs import MAX_SLIPPAGE, fill_slippage
from signalbot.backtest.market import CoinMarket
from signalbot.backtest.trade import HALT_SLIPPAGE
from signalbot.config import BacktestConfig

# Kept as cash for costs, so it never uses leverage.
CASH_BUFFER = 0.005


@dataclass(frozen=True)
class HoldResult:
    equity: pd.Series
    costs: float  # fees and slippage
    funding: float  # negative means paid

    def __post_init__(self) -> None:
        values = [*self.equity, self.costs, self.funding]
        if not np.isfinite(values).all():
            raise ValueError("buy-and-hold equity, costs and funding must be finite numbers")

    @property
    def total_return(self) -> float:
        return float(self.equity.iloc[-1] / self.equity.iloc[0] - 1)

    @property
    def max_drawdown(self) -> float:
        return float((1 - self.equity / self.equity.cummax()).max())


class _Account:
    def __init__(self, markets: Mapping[str, CoinMarket], config: BacktestConfig) -> None:
        self.markets = markets
        self.config = config
        self.cash = config.starting_equity
        self.costs = 0.0
        self.funding = 0.0
        self.held: dict[str, float] = {}

    def price(self, name: str, row: int) -> float:
        """The latest traded close."""
        return float(self.markets[name].last_close[row])

    def value(self, row: int) -> float:
        return self.cash + sum(q * self.price(name, row) for name, q in self.held.items())

    def settle(self, name: str, rate: float, row: int) -> None:
        if name not in self.held:
            # It might not have a price yet, and zero coins x a missing price is NaN.
            return
        amount = -rate * self.held[name] * self.price(name, row)
        self.cash += amount
        self.funding += amount

    def trade(self, name: str, quantity: float, raw: float, bar: int, multiple: float = 1.0) -> None:
        """Buy or sell at a price, with slippage from that bar's conditions."""
        share = fill_slippage(self.config, self.markets[name], bar, abs(quantity) * raw)
        share = min(share * multiple, MAX_SLIPPAGE)
        fill = raw * (1 + np.sign(quantity) * share)
        fee = abs(quantity) * fill * self.config.taker_fee
        self.cash -= quantity * fill + fee
        self.costs += abs(quantity) * abs(fill - raw) + fee
        left = self.held.get(name, 0.0) + quantity
        if abs(left) * raw < 1e-6:
            self.held.pop(name, None)
        else:
            self.held[name] = left

    def sell_all(self, name: str, row: int) -> None:
        """Sell at the next open, or at the last traded price with 3x slippage."""
        market, quantity = self.markets[name], self.held[name]
        bar = row + 1
        if bar < len(market.times) and market.tradable[bar]:
            self.trade(name, -quantity, float(market.open[bar]), bar)
        else:
            traded = int(np.flatnonzero(market.tradable[: row + 1])[-1])
            self.trade(name, -quantity, float(market.close[traded]), traded, HALT_SLIPPAGE)

    def rebalance(self, coins: Sequence[str], row: int) -> None:
        """Hold equal amounts of each coin that's trading at the next bar."""
        for name in [name for name in self.held if name not in coins]:
            self.sell_all(name, row)
        bar = row + 1
        target = self.value(row) * (1 - CASH_BUFFER) / len(coins)
        changes = {}
        for name in coins:
            market = self.markets[name]
            if market.tradable[bar]:
                price = float(market.open[bar])
                changes[name] = target / price - self.held.get(name, 0.0)
        # Sell first, so there's cash to buy with.
        for name, quantity in sorted(changes.items(), key=lambda item: (item[1] > 0, item[0])):
            price = float(self.markets[name].open[bar])
            if quantity > 0:
                # Allow for costs. This can buy less than planned, but never borrows.
                affordable = max(self.cash, 0.0) * (1 - CASH_BUFFER) / price
                quantity = min(quantity, affordable)
            if abs(quantity) * price >= self.config.min_order_value:
                self.trade(name, quantity, price, bar)


def buy_and_hold(
    markets: Mapping[str, CoinMarket],
    lists: Mapping[date, Sequence[str]],
    config: BacktestConfig,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> HoldResult:
    """Hold equal amounts of each list's coins, without leverage.

    It rebalances at the first bar of each month that has a list, using only
    what was known then. A coin can't be bought if it isn't trading. Everything
    is sold at the last close. Equity is at each 15m close.
    """
    times = next(iter(markets.values())).times
    first, last = (int(row) for row in times.get_indexer([start, end]))
    if first < 0 or last < 0 or last <= first:
        raise ValueError("the period must be on the time grid")
    rebalances: dict[int, Sequence[str]] = {}
    for month, coins in lists.items():
        time = pd.Timestamp(month, tz="UTC")
        if start <= time < end:
            rebalances[int(times.get_indexer([time])[0])] = coins
    if first not in rebalances:
        raise ValueError("the first month needs a list")

    events: dict[int, list[tuple[str, float]]] = defaultdict(list)
    for name, market in markets.items():
        for event in market.funding:
            if first < event.row <= last:
                events[event.row].append((name, event.rate))

    account = _Account(markets, config)
    values = np.empty(last - first + 1)
    for row in range(first, last + 1):
        for name, rate in events.get(row, []):
            account.settle(name, rate, row)
        values[row - first] = account.value(row)
        if row in rebalances:
            account.rebalance(rebalances[row], row)
    for name in list(account.held):
        traded = int(np.flatnonzero(markets[name].tradable[: last + 1])[-1])
        multiple = 1.0 if traded == last else HALT_SLIPPAGE
        quantity = account.held[name]
        account.trade(name, -quantity, account.price(name, last), traded, multiple)
    values[-1] = account.cash
    return HoldResult(
        pd.Series(values, index=times[first : last + 1]), account.costs, account.funding
    )
