"""Performance metrics. Every result is after all costs unless it says otherwise.

- R: net result / the risk planned at entry
- Percent: net result / equity at entry. Profit factor uses this too.
- A trade that exactly breaks even counts as a loss.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from signalbot.backtest.engine import equity_curve
from signalbot.backtest.market import CoinMarket
from signalbot.backtest.trade import Trade
from signalbot.config import BacktestConfig
from signalbot.regime.classifier import Regime
from signalbot.setups.base import LONG

SMALL_SAMPLE = 30
BOOTSTRAP_RUNS = 10_000
WEEK = pd.Timedelta(days=7)

COLUMNS = (
    "symbol", "direction", "regime", "year", "entry_time", "exit_time", "exit_row", "reason",
    "r", "gross_r", "percent", "slippage_r", "fees_r", "funding_r", "flags",
)  # fmt: skip


@dataclass(frozen=True)
class Period:
    """The test period, including the start but not the end."""

    start: pd.Timestamp
    end: pd.Timestamp

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError("the period must end after it starts")

    @property
    def weeks(self) -> float:
        return (self.end - self.start) / WEEK


@dataclass(frozen=True)
class Metrics:
    """None means it can't be calculated. It never means zero."""

    trades: int
    trades_per_week: float  # weeks without trades count too
    win_rate: float | None
    average_gross_r: float | None  # before costs
    expectancy_r: float | None
    expectancy_percent: float | None
    profit_factor: float | None  # None if there are no losing trades
    max_drawdown: float | None  # share of the highest equity so far, including open positions
    longest_losing_streak: int
    exposure: float  # share of the time with at least one open position
    slippage_r: float | None  # average cost per trade
    fees_r: float | None
    funding_r: float | None  # negative means paid
    interval: tuple[float, float] | None  # 95% range for expectancy in R

    @property
    def small_sample(self) -> bool:
        return self.trades < SMALL_SAMPLE


def _row(trade: Trade) -> dict[str, Any]:
    entry = trade.entry
    return {
        "symbol": entry.symbol,
        "direction": "long" if entry.direction == LONG else "short",
        "regime": Regime(int(entry.context.get("regime", Regime.UNKNOWN))).name,
        "year": trade.entry_time.year,
        "entry_time": trade.entry_time,
        "exit_time": trade.exit_time,
        "exit_row": trade.exit_row,
        "reason": trade.exit_reason,
        "r": trade.r,
        "gross_r": trade.gross_r,
        "percent": 100 * trade.net / entry.equity,
        "slippage_r": trade.slippage / entry.risk,
        "fees_r": trade.fees / entry.risk,
        "funding_r": trade.funding / entry.risk,
        "flags": trade.flags,
    }


def trade_table(trades: Iterable[Trade]) -> pd.DataFrame:
    """One row per trade, in exit order."""
    table = pd.DataFrame([_row(trade) for trade in trades], columns=list(COLUMNS))
    return table.sort_values(["exit_row", "entry_time", "symbol"], ignore_index=True)


def calculate(
    trades: Iterable[Trade],
    equity: pd.Series,
    period: Period,
) -> Metrics:
    """Metrics for trades that entered during the period."""
    chosen = [t for t in trades if period.start <= t.entry_time < period.end]
    table = trade_table(chosen)

    def mean(column: str) -> float | None:
        return float(table[column].mean()) if len(table) else None

    wins = table["r"] > 0
    gains = table.loc[table["percent"] > 0, "percent"].sum()
    losses = -table.loc[table["percent"] < 0, "percent"].sum()
    return Metrics(
        trades=len(table),
        trades_per_week=len(table) / period.weeks,
        win_rate=float(wins.mean()) if len(table) else None,
        average_gross_r=mean("gross_r"),
        expectancy_r=mean("r"),
        expectancy_percent=mean("percent"),
        profit_factor=float(gains / losses) if losses > 0 else None,
        max_drawdown=max_drawdown(equity) if len(table) else None,
        longest_losing_streak=longest_losing_streak(wins),
        exposure=exposure(table, period),
        slippage_r=mean("slippage_r"),
        fees_r=mean("fees_r"),
        funding_r=mean("funding_r"),
        interval=weekly_interval(table, period),
    )


def max_drawdown(equity: pd.Series) -> float:
    """The largest drop from an earlier high. 0.1 means 10%."""
    if not len(equity):
        return 0.0
    return float((1 - equity / equity.cummax()).max())


def longest_losing_streak(wins: Iterable[bool]) -> int:
    longest = current = 0
    for won in wins:
        current = 0 if won else current + 1
        longest = max(longest, current)
    return longest


def exposure(table: pd.DataFrame, period: Period) -> float:
    """Overlapping trades count once. Time after the period doesn't count."""
    covered = pd.Timedelta(0)
    reached = period.start
    for start, end in sorted(zip(table["entry_time"], table["exit_time"], strict=True)):
        end = min(end, period.end)
        if end > reached:
            covered += end - max(start, reached)
            reached = end
    return covered / (period.end - period.start)


def weekly_interval(
    table: pd.DataFrame, period: Period, runs: int = BOOTSTRAP_RUNS
) -> tuple[float, float] | None:
    """A 95% range for expectancy in R, from repeatedly resampling whole weeks.

    Trades in the same week often move together, so weeks are kept whole. Weeks
    without trades are included. It doesn't correct for testing many variants.
    """
    weeks = int(np.ceil(period.weeks))
    if weeks < 2 or len(table) < 2:
        return None
    number = ((table["entry_time"] - period.start) // WEEK).to_numpy(int)
    totals = np.bincount(number, weights=table["r"].to_numpy(float), minlength=weeks)
    counts = np.bincount(number, minlength=weeks)
    if np.count_nonzero(counts) < 2:
        return None
    random = np.random.default_rng(0)  # the same data always gives the same range
    drawn = random.integers(0, weeks, size=(runs, weeks))
    total, count = totals[drawn].sum(axis=1), counts[drawn].sum(axis=1)
    means = total[count > 0] / count[count > 0]
    low, high = np.quantile(means, [0.025, 0.975])
    return float(low), float(high)


def by_group(
    trades: Iterable[Trade],
    groups: Mapping[str, Iterable[Trade]],
    markets: Mapping[str, CoinMarket],
    config: BacktestConfig,
    period: Period,
) -> dict[str, Metrics]:
    """Metrics for each group, as if its trades were the only ones.

    Drawdown uses only that group's trades. Sizes stay the same as in the full run.
    """
    known = {id(trade) for trade in trades}
    times = next(iter(markets.values())).times
    result = {}
    for name, members in groups.items():
        chosen = list(members)
        if any(id(trade) not in known for trade in chosen):
            raise ValueError(f"group {name!r} has trades from another run")
        curve = equity_curve(chosen, markets, times, config)
        result[name] = calculate(chosen, curve, period)
    return result


def split(trades: Iterable[Trade], column: str) -> dict[str, list[Trade]]:
    """Group trades by a `trade_table` column, such as regime, symbol or year."""
    found: dict[str, list[Trade]] = {}
    for trade in trades:
        found.setdefault(str(_row(trade)[column]), []).append(trade)
    return dict(sorted(found.items()))
