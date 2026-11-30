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

# Kept as cash when buying, to pay for costs.
CASH_BUFFER = 0.005
# Raised on top of a shortfall, so rounding can't leave cash just below zero.
ROUNDING = 1e-6


@dataclass(frozen=True)
class HoldResult:
    equity: pd.Series
    costs: float  # fees and slippage
    funding: float  # negative means paid
    # After any orders at each row. Exposure is the value held / equity. It can
    # be above 1 only if funding is due and no coin held is trading.
    lowest_cash: float = 0.0
    highest_exposure: float = 0.0
    cover_sales: int = 0  # sales to pay funding

    def __post_init__(self) -> None:
        values = [
            *self.equity, self.costs, self.funding, self.lowest_cash, self.highest_exposure,
        ]  # fmt: skip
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
        self.cover_sales = 0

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

    def fill(
        self, name: str, quantity: float, raw: float, bar: int, multiple: float = 1.0
    ) -> tuple[float, float]:
        """The fill price and fee, with slippage from that bar's conditions."""
        share = fill_slippage(self.config, self.markets[name], bar, abs(quantity) * raw)
        share = min(share * multiple, MAX_SLIPPAGE)
        fill = raw * (1 + np.sign(quantity) * share)
        return fill, abs(quantity) * fill * self.config.taker_fee

    def trade(
        self, name: str, quantity: float, raw: float, bar: int, multiple: float = 1.0
    ) -> None:
        fill, fee = self.fill(name, quantity, raw, bar, multiple)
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

    def cover(self, row: int) -> None:
        """If cash is negative, sell just enough at the next open to bring it to zero.

        This only holds coins and never shorts, so exposure can't be above 1x
        unless cash is negative. It sells the largest holding first. Each sale
        raises enough after its own slippage and fee, like an order to raise a
        set amount of cash. It's at least the minimum order, or the whole holding
        if that's smaller. If nothing is trading, it tries again at the next row.
        """
        bar = row + 1
        # Choose using only prices known at this row.
        largest = sorted(
            self.held, key=lambda name: (-self.held[name] * self.price(name, row), name)
        )
        for name in largest:
            if self.cash >= 0:
                return
            if not self.markets[name].tradable[bar]:
                continue
            price = float(self.markets[name].open[bar])
            quantity = self._quantity_to_raise(name, -self.cash + ROUNDING, price, bar)
            quantity = max(quantity, self.config.min_order_value / price)
            self.trade(name, -min(quantity, self.held[name]), price, bar)
            self.cover_sales += 1

    def _quantity_to_raise(self, name: str, amount: float, price: float, bar: int) -> float:
        """How much to sell to raise this amount after costs, or the whole holding."""

        def raised(quantity: float) -> float:
            fill, fee = self.fill(name, -quantity, price, bar)
            return quantity * fill - fee

        low, high = 0.0, self.held[name]
        if raised(high) <= amount:
            return high
        # Larger orders have more slippage, so there's no simple formula.
        for _ in range(60):
            middle = (low + high) / 2
            if raised(middle) < amount:
                low = middle
            else:
                high = middle
        return high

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

    If funding makes cash negative, it sells just enough to cover that. It rebalances at the first bar of each month that has a list, using only
    what was known then. A coin can't be bought if it isn't trading. Everything
    is sold at the last close. Equity is at each 15m close, before any orders
    at that time, because those fill at the next open.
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
    lowest_cash, highest_exposure = account.cash, 0.0
    for row in range(first, last + 1):
        for name, rate in events.get(row, []):
            account.settle(name, rate, row)
        values[row - first] = account.value(row)
        if row in rebalances:
            account.rebalance(rebalances[row], row)
        if row == last:
            break  # everything is sold below
        if account.cash < 0:
            account.cover(row)
        equity = account.value(row)
        lowest_cash = min(lowest_cash, account.cash)
        highest_exposure = max(highest_exposure, (equity - account.cash) / equity)
    for name in list(account.held):
        traded = int(np.flatnonzero(markets[name].tradable[: last + 1])[-1])
        multiple = 1.0 if traded == last else HALT_SLIPPAGE
        quantity = account.held[name]
        account.trade(name, -quantity, account.price(name, last), traded, multiple)
    values[-1] = account.cash
    return HoldResult(
        pd.Series(values, index=times[first : last + 1]),
        account.costs,
        account.funding,
        lowest_cash,
        highest_exposure,
        account.cover_sales,
    )
