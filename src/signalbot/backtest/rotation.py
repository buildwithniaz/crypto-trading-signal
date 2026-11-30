"""Portfolio backtest for strategies that hold target weights, long or short.

Each period starts and ends with no positions. A row's equity is measured
before anything else happens at that row. Orders are decided at a row and
filled at the next open, or later if delayed.
"""

import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

import numpy as np

from signalbot.backtest.costs import MAX_SLIPPAGE, fill_slippage
from signalbot.backtest.market import CoinMarket
from signalbot.backtest.trade import HALT_BARS, HALT_SLIPPAGE
from signalbot.config import BacktestConfig

DAY_BARS = 96
CASH_BUFFER = 0.005  # the share of each target kept as cash for costs
ROUNDING = 1e-6

# The target weights at each decision row. An empty dict closes everything.
Plan = Mapping[int, Mapping[str, float]]


@dataclass(frozen=True)
class Daily:
    """One value per UTC day, in dollars. Net = gross - slippage - fees + funding."""

    start_equity: np.ndarray
    net: np.ndarray
    slippage: np.ndarray
    fees: np.ndarray
    funding: np.ndarray  # negative means paid
    active: np.ndarray  # whether anything was held that day
    coins: Mapping[str, np.ndarray]  # each coin's net profit

    def share(self, values: np.ndarray) -> np.ndarray:
        """As a share of the day's starting equity. After losing everything, it's 0."""
        has_equity = self.start_equity > 0
        return np.where(has_equity, values / np.where(has_equity, self.start_equity, 1.0), 0.0)

    @property
    def returns(self) -> np.ndarray:
        return self.share(self.net)

    @property
    def before_costs(self) -> np.ndarray:
        """The same positions, before fees and slippage. Funding is still included."""
        return self.share(self.net + self.slippage + self.fees)


@dataclass(frozen=True)
class RotationResult:
    # At each 15m close from the start row to the end row. Without a curve, it
    # has one value per day instead.
    equity: np.ndarray
    daily: Daily
    orders: int
    turnover: float  # each order's value / equity, added up
    rebalances: int
    highest_exposure: float  # total value of all positions / equity
    lowest_cash: float
    highest_slippage: float  # any single fill's, as a share of price
    ruined: bool  # equity reached 0
    skipped: Mapping[str, int]  # orders that weren't placed, by reason
    flags: Mapping[str, int]


@dataclass(frozen=True)
class CoinEvents:
    """What happens to one coin during a period. This never depends on positions."""

    settlements: tuple[tuple[int, float], ...]
    # The row where trading has been stopped for long enough to close a position.
    halts: tuple[int, ...]
    gaps: tuple[tuple[int, int, float], ...]


def coin_events(market: CoinMarket, start: int, end: int) -> CoinEvents:
    first = bisect_right(market.funding, start - 1, key=lambda event: event.row)
    last = bisect_right(market.funding, end, key=lambda event: event.row)
    stopped = np.flatnonzero(~market.tradable[: end + 1])
    halts = []
    if len(stopped):
        runs = np.split(stopped, np.flatnonzero(np.diff(stopped) > 1) + 1)
        closes = (int(run[HALT_BARS - 1]) for run in runs if len(run) >= HALT_BARS)
        halts = [row for row in closes if start < row < end]
    return CoinEvents(
        tuple((event.row, event.rate) for event in market.funding[first:last]),
        tuple(halts),
        tuple(gap for gap in market.funding_gaps if gap[0] < end and gap[1] > start),
    )


def period_events(
    markets: Mapping[str, CoinMarket], names: Iterable[str], start: int, end: int
) -> dict[str, CoinEvents]:
    return {name: coin_events(markets[name], start, end) for name in sorted(set(names))}


@dataclass
class _Flow:
    """One coin's running totals."""

    cash: float = 0.0
    slippage: float = 0.0
    fees: float = 0.0
    funding: float = 0.0


@dataclass
class _Account:
    markets: Mapping[str, CoinMarket]
    config: BacktestConfig
    cash: float
    held: dict[str, float] = field(default_factory=dict)
    flows: dict[str, _Flow] = field(default_factory=lambda: defaultdict(_Flow))
    orders: int = 0
    turnover: float = 0.0
    highest_slippage: float = 0.0

    def price(self, name: str, row: int) -> float:
        """The latest traded close."""
        return float(self.markets[name].last_close[row])

    def value(self, row: int) -> float:
        return self.cash + sum(q * self.price(name, row) for name, q in self.held.items())

    def fill(
        self, name: str, quantity: float, raw: float, bar: int, multiple: float = 1.0
    ) -> tuple[float, float]:
        """The fill price and fee, with slippage from that bar's conditions."""
        share = fill_slippage(self.config, self.markets[name], bar, abs(quantity) * raw)
        share = min(share * multiple, MAX_SLIPPAGE)
        price = raw * (1 + math.copysign(share, quantity))
        return price, abs(quantity) * price * self.config.taker_fee

    def trade(
        self,
        name: str,
        quantity: float,
        raw: float,
        bar: int,
        equity: float,
        multiple: float = 1.0,
    ) -> None:
        price, fee = self.fill(name, quantity, raw, bar, multiple)
        paid = quantity * price + fee
        flow = self.flows[name]
        flow.cash -= paid
        flow.slippage += abs(quantity) * abs(price - raw)
        flow.fees += fee
        self.cash -= paid
        self.orders += 1
        self.turnover += abs(quantity) * raw / equity if equity > 0 else 0.0
        self.highest_slippage = max(self.highest_slippage, abs(price / raw - 1))
        left = self.held.get(name, 0.0) + quantity
        if abs(left) * raw < ROUNDING:
            self.held.pop(name, None)
        else:
            self.held[name] = left

    def pay(self, name: str, amount: float) -> None:
        self.flows[name].cash += amount
        self.flows[name].funding += amount
        self.cash += amount


def run_rotation(
    plan: Plan,
    markets: Mapping[str, CoinMarket],
    config: BacktestConfig,
    start: int,
    end: int,
    *,
    long_only: bool,
    equity: float | None = None,
    delay_bars: int = 0,
    curve: bool = True,
    events: Mapping[str, CoinEvents] | None = None,
) -> RotationResult:
    """One period, from row `start` to row `end`. Both must be at midnight UTC.

    With `long_only`, coins are sold to pay any negative balance, so it never
    uses leverage. Without `curve`, equity has only one value per day, which is
    faster for random simulations. They can also share their `events`.
    """
    times = next(iter(markets.values())).times
    if any(times[row] != times[row].normalize() for row in (start, end)) or end <= start:
        raise ValueError("a period must start and end at midnight UTC, in time order")
    if any(not start <= row < end - 1 - delay_bars for row in plan):
        raise ValueError("every decision needs time to fill inside its period")
    used = sorted({name for weights in plan.values() for name in weights})
    if events is None:
        events = period_events(markets, used, start, end)
    money = config.starting_equity if equity is None else equity
    run = _Run(
        plan, _Account(markets, config, money), {name: events[name] for name in used},
        start, end, long_only, delay_bars, curve,
    )  # fmt: skip
    return run.run()


class _Run:
    def __init__(
        self,
        plan: Plan,
        account: _Account,
        events: Mapping[str, CoinEvents],
        start: int,
        end: int,
        long_only: bool,
        delay: int,
        curve: bool,
    ) -> None:
        self.plan, self.account, self.events = plan, account, events
        self.markets, self.config = account.markets, account.config
        self.start, self.end = start, end
        self.long_only, self.delay = long_only, delay
        self.days = (end - start) // DAY_BARS
        self.step = 1 if curve else DAY_BARS
        self.values = np.zeros((end - start) // self.step + 1)
        self.active = np.zeros(self.days, dtype=bool)
        # Each coin's totals and value at the start of each day, and at the end.
        self.totals = {name: np.zeros((self.days + 1, 4)) for name in events}
        self.worth = {name: np.zeros(self.days + 1) for name in events}
        self.orders: dict[int, dict[str, float]] = {}  # fill row -> target quantities
        self.closing: set[str] = set()  # waiting for trading to start again
        self.gap_costs: dict[tuple[str, int], float] = {}
        self.highest_exposure = 0.0
        self.lowest_cash = account.cash
        self.ruined_at: int | None = None
        self.skipped: dict[str, int] = defaultdict(int)
        self.flags: dict[str, int] = defaultdict(int)

        self.settlements: dict[int, list[tuple[str, float]]] = defaultdict(list)
        self.halts: dict[int, list[str]] = defaultdict(list)
        rows = set(plan) | {row + delay for row in plan}
        for name, found in events.items():
            for row, rate in found.settlements:
                self.settlements[row].append((name, rate))
            for row in found.halts:
                self.halts[row].append(name)
            for gap_start, gap_end, _ in found.gaps:
                rows |= set(range(max(start, gap_start), min(end, gap_end) + 1))
        rows |= self.settlements.keys() | self.halts.keys()
        self.rows = sorted(row for row in rows if start <= row < end)

    # --- the loop ------------------------------------------------------------------

    def run(self) -> RotationResult:
        row = self.start
        self._record(row, row)
        while self.ruined_at is None and row < self.end:
            self._process(row)
            following = self._next(row)
            self._hold(row, following)
            row = following
        if self.ruined_at is None:
            self._finish()
        return self._result()

    def _next(self, row: int) -> int:
        # A waiting close, or a balance that's still negative, is tried at every row.
        if self.closing or (self.long_only and self.account.cash < 0 and self.account.held):
            return row + 1
        position = bisect_right(self.rows, row)
        return self.rows[position] if position < len(self.rows) else self.end

    def _process(self, row: int) -> None:
        account = self.account
        before = dict(account.held)
        traded: set[str] = set()
        for name in self.halts.get(row, ()):
            if name in account.held:
                self._close_halted(name, row)
                traded.add(name)
        if row in self.plan:
            self.orders[row + self.delay] = self._targets(self.plan[row], row)
        if row in self.orders:
            traded |= self._place(self.orders.pop(row), row)
        self.closing &= account.held.keys()
        for name in sorted(self.closing):
            if self._can_trade(name, row):
                price = float(self.markets[name].open[row + 1])
                equity = account.value(row)
                account.trade(name, -account.held[name], price, row + 1, equity)
                traded.add(name)
        self.closing &= account.held.keys()

        received = self._settle(row, before, traded)
        self._charge_gaps(row)
        while self.long_only and account.cash < 0:
            sold = self._cover(row)
            if not sold:
                break
            for name in sorted(sold & received.keys()):
                # It was traded at a settlement, so it can't get a payment.
                account.pay(name, -received.pop(name))
        self.lowest_cash = min(self.lowest_cash, account.cash)

    def _hold(self, row: int, following: int) -> None:
        """Keep the same positions until just before the next event."""
        account = self.account
        if account.held:
            first = (row - self.start) // DAY_BARS
            self.active[first : (following - 1 - self.start) // DAY_BARS + 1] = True
        value = account.value(row)
        if value <= 0:
            self.ruined_at = row + 1
            return
        gross = sum(abs(q) * account.price(name, row) for name, q in account.held.items())
        self.highest_exposure = max(self.highest_exposure, gross / value)
        self._record(row + 1, following)

    def _record(self, first: int, last: int) -> None:
        """Save equity and each coin's totals for the rows from `first` to `last`."""
        account = self.account
        low = (first - self.start + self.step - 1) // self.step
        high = (last - self.start) // self.step
        if high >= low:
            rows = self.start + self.step * np.arange(low, high + 1)
            total, gross = np.full(len(rows), account.cash), np.zeros(len(rows))
            for name, quantity in account.held.items():
                value = quantity * self.markets[name].last_close[rows]
                total += value
                gross += np.abs(value)
            lost = np.flatnonzero(total <= 0)
            if len(lost):
                # The account is closed here, so later prices can't win it back.
                self.ruined_at = int(rows[lost[0]])
                total, gross = total[: lost[0]], gross[: lost[0]]
                last = self.ruined_at - 1
            self.values[low : low + len(total)] = total
            if len(total):
                self.highest_exposure = max(
                    self.highest_exposure, float((gross / total).max())
                )
        for day in range(
            (first - self.start + DAY_BARS - 1) // DAY_BARS,
            (last - self.start) // DAY_BARS + 1,
        ):
            for name in self.events:
                flow = account.flows[name]
                self.totals[name][day] = (flow.cash, flow.slippage, flow.fees, flow.funding)
                held = account.held.get(name)
                at = self.start + day * DAY_BARS
                self.worth[name][day] = held * account.price(name, at) if held else 0.0

    # --- orders --------------------------------------------------------------------

    def _can_trade(self, name: str, row: int) -> bool:
        return bool(self.markets[name].tradable[row + 1])

    def _targets(self, weights: Mapping[str, float], row: int) -> dict[str, float]:
        """Target quantities, using only what's known at this row."""
        account = self.account
        equity = max(account.value(row), 0.0) * (1 - CASH_BUFFER)
        values = {name: weight * equity for name, weight in weights.items() if weight}
        scale = 1.0
        for name, value in values.items():
            volume = float(self.markets[name].past_volume[row])
            if not volume > 0:
                raise ValueError(f"{name} was chosen without a known volume")
            room = volume * self.config.max_volume_share
            now = account.held.get(name, 0.0) * account.price(name, row)
            if now * value > 0:
                room += abs(now)
            # When it changes sides, closing the old one isn't limited.
            if value:
                scale = min(scale, room / abs(value))
        if scale < 1:
            self.flags["all targets made smaller by the volume limit"] += 1
        return {
            name: scale * value / account.price(name, row) for name, value in values.items()
        }

    def _place(self, targets: Mapping[str, float], row: int) -> set[str]:
        """Fill at the next open. Sales go first, so there's cash to buy with."""
        account, bar = self.account, row + 1
        equity = account.value(row)
        self.closing.clear()
        changes: dict[str, float] = {}
        for name in sorted({*account.held, *targets}):
            held, target = account.held.get(name, 0.0), targets.get(name, 0.0)
            if not self._can_trade(name, row):
                if held and held * target <= 0:
                    self.closing.add(name)
                    self.flags["waited for trading before closing"] += 1
                else:
                    self.skipped["no trading at the order"] += 1
                continue
            change = target - held
            small = abs(change) * float(self.markets[name].open[bar])
            if target and small < self.config.min_order_value:
                self.skipped["change under the minimum order"] += 1
            elif change:
                changes[name] = change
        traded = set()
        for name, change in sorted(changes.items(), key=lambda item: (item[1] > 0, item[0])):
            price = float(self.markets[name].open[bar])
            if self.long_only and change > 0:
                # This can buy less than planned, but never borrows.
                affordable = max(account.cash, 0.0) * (1 - CASH_BUFFER) / price
                change = min(change, affordable)
                if change * price < self.config.min_order_value:
                    self.skipped["not enough cash"] += 1
                    continue
            account.trade(name, change, price, bar, equity)
            traded.add(name)
        return traded

    def _close_halted(self, name: str, row: int) -> None:
        """Close at the last traded price, after waiting the full 24 hours."""
        market, equity = self.markets[name], self.account.value(row)
        bar = int(np.flatnonzero(market.tradable[: row + 1])[-1])
        price = float(market.close[bar])
        self.account.trade(name, -self.account.held[name], price, bar, equity, HALT_SLIPPAGE)
        self.flags["trading stopped"] += 1

    def _cover(self, row: int) -> set[str]:
        """Sell just enough to pay a negative balance, as buy-and-hold does."""
        account, bar = self.account, row + 1
        equity = account.value(row)
        sold = set()
        for name in sorted(
            account.held, key=lambda name: (-account.held[name] * account.price(name, row), name)
        ):
            if account.cash >= 0:
                break
            if not self._can_trade(name, row):
                continue
            price = float(self.markets[name].open[bar])
            quantity = self._quantity_to_raise(name, -account.cash + ROUNDING, price, bar)
            quantity = max(quantity, self.config.min_order_value / price)
            account.trade(name, -min(quantity, account.held[name]), price, bar, equity)
            self.flags["sold to pay a negative balance"] += 1
            sold.add(name)
        return sold

    def _quantity_to_raise(self, name: str, amount: float, price: float, bar: int) -> float:
        """How much to sell to raise this amount after costs, or the whole holding."""

        def raised(quantity: float) -> float:
            fill, fee = self.account.fill(name, -quantity, price, bar)
            return quantity * fill - fee

        low, high = 0.0, self.account.held[name]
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

    # --- funding -------------------------------------------------------------------

    def _settlement_price(self, name: str, row: int) -> float:
        """The next open, as for single trades. The last row can't use a later bar."""
        market = self.markets[name]
        if row < self.end and market.tradable[row + 1]:
            return float(market.open[row + 1])
        return float(market.last_close[row])

    def _settle(
        self, row: int, before: Mapping[str, float], traded: set[str]
    ) -> dict[str, float]:
        """Pay or charge funding. Returns what each coin received."""
        received: dict[str, float] = {}
        for name, rate in self.settlements.get(row, ()):
            old, new = before.get(name, 0.0), self.account.held.get(name, 0.0)
            if not old and not new:
                continue
            price = self._settlement_price(name, row)
            amount = -rate * new * price
            if name in traded:
                # Nobody can tell which came first, so use the worse size.
                amount = min(0.0, amount, -rate * old * price)
            self.account.pay(name, amount)
            if amount > 0:
                received[name] = amount
        return received

    def _charge_gaps(self, row: int) -> None:
        """Missing funding costs the larger nearby rate on the largest size held then."""
        for name, found in self.events.items():
            for gap_start, gap_end, rate in found.gaps:
                key = (name, gap_start)
                held = self.account.held.get(name, 0.0)
                if gap_start <= row < gap_end and held:
                    cost = rate * abs(held) * self._settlement_price(name, row)
                    self.gap_costs[key] = max(self.gap_costs.get(key, 0.0), cost)
                if row >= gap_end and key in self.gap_costs:
                    self._pay_gap(key)

    def _pay_gap(self, key: tuple[str, int]) -> None:
        self.account.pay(key[0], -self.gap_costs.pop(key))
        self.flags["missing funding, cautious cost used"] += 1

    # --- the end ---------------------------------------------------------------------

    def _finish(self) -> None:
        """Close everything at the last close, with normal costs."""
        account, row = self.account, self.end
        before, equity = dict(account.held), account.value(row)
        for name in sorted(before):
            market = self.markets[name]
            bar = int(np.flatnonzero(market.tradable[: row + 1])[-1])
            multiple = 1.0
            if bar != row:
                multiple = HALT_SLIPPAGE
                self.flags["not trading at the end of the period"] += 1
            price = float(market.close[bar])
            account.trade(name, -before[name], price, bar, equity, multiple)
        self._settle(row, before, set(before))
        for key in sorted(self.gap_costs):
            self._pay_gap(key)
        self.lowest_cash = min(self.lowest_cash, account.cash)
        self._record(row, row)

    def _result(self) -> RotationResult:
        snapshots = self.values[:: DAY_BARS // self.step]
        coins, parts = {}, np.zeros((self.days, 4))
        for name in self.events:
            if self.ruined_at is not None:
                # Nothing after the last full day before it was lost.
                after = (self.ruined_at - 1 - self.start) // DAY_BARS + 1
                self.totals[name][after:] = self.totals[name][after - 1]
                self.worth[name][after:] = self.worth[name][after - 1]
            parts += np.diff(self.totals[name], axis=0)
            coins[name] = np.diff(self.totals[name][:, 0] + self.worth[name])
        daily = Daily(
            start_equity=snapshots[:-1].copy(),
            net=np.diff(snapshots),
            slippage=parts[:, 1],
            fees=parts[:, 2],
            funding=parts[:, 3],
            active=self.active,
            coins=coins,
        )
        if not (np.isfinite(self.values).all() and np.isfinite(parts).all()):
            raise RuntimeError("portfolio results must be finite numbers")
        if self.ruined_at is None:
            difference = daily.net - sum(coins.values(), np.zeros(self.days))
            if np.abs(difference).max() > 1e-6:
                raise RuntimeError("the coins' results don't add up to the total")
        account = self.account
        return RotationResult(
            equity=self.values,
            daily=daily,
            orders=account.orders,
            turnover=account.turnover,
            rebalances=len(self.plan),
            highest_exposure=self.highest_exposure,
            lowest_cash=self.lowest_cash,
            highest_slippage=account.highest_slippage,
            ruined=self.ruined_at is not None,
            skipped=dict(self.skipped),
            flags=dict(self.flags),
        )
