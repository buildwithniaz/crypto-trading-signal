"""Walk-forward testing. Variants are chosen using only each fold's training period."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum

import pandas as pd

from signalbot.backtest.engine import BacktestResult, RunOptions, run_backtest
from signalbot.backtest.trade import Trade
from signalbot.config import BacktestConfig
from signalbot.marketdata.oi import STATUS_CODES
from signalbot.marketdata.scope import HOLDOUT_START
from signalbot.research.dataset import Dataset
from signalbot.research.metrics import Period
from signalbot.setups.base import LONG, SHORT, Strategy, Variant

DEVELOPMENT_START = pd.Timestamp("2023-03-01", tz="UTC")
DEVELOPMENT_END = pd.Timestamp(HOLDOUT_START)
TRAIN_MONTHS = 6
TEST_MONTHS = 3
MIN_TRAIN_TRADES = 30
# No entries this close to the end of a period, so every trade finishes inside it.
# 24 hours for the longest time stop, 24 if trading stops, and 1 to spare.
MARGIN = pd.Timedelta(hours=49)

EXTREME_FUNDING = 0.9


class Filter(Enum):
    NONE = "none"
    FUNDING = "funding"
    OI = "oi"
    BOTH = "funding+oi"


@dataclass(frozen=True)
class Fold:
    name: str
    train: Period
    test: Period


@dataclass(frozen=True)
class Breakdown:
    """Average R per trade, before and after each cost. Never used to choose a variant."""

    gross_r: float
    slippage_r: float
    fees_r: float
    funding_r: float  # negative means paid
    highest_slippage: float  # any single fill's, as a share of price


@dataclass(frozen=True)
class TrainScore:
    variant: str
    trades: int
    expectancy_r: float | None
    breakdown: Breakdown | None = None  # None without trades


@dataclass(frozen=True)
class FoldChoice:
    fold: Fold
    scores: tuple[TrainScore, ...]
    chosen: Variant | None  # None means don't trade this fold


def make_folds() -> list[Fold]:
    """Each has 6 months of training, then 3 months of testing. They move 3 months at a time."""
    folds = []
    start = DEVELOPMENT_START
    while True:
        middle = start + pd.DateOffset(months=TRAIN_MONTHS)
        end = middle + pd.DateOffset(months=TEST_MONTHS)
        if end > DEVELOPMENT_END:
            return folds
        name = f"{len(folds) + 1}: {middle:%Y-%m} to {end - pd.Timedelta(days=1):%Y-%m}"
        folds.append(Fold(name, Period(start, middle), Period(middle, end)))
        start += pd.DateOffset(months=TEST_MONTHS)


def final_training() -> Period:
    """The last 6 months before the holdout, used to choose each final variant."""
    return Period(DEVELOPMENT_END - pd.DateOffset(months=TRAIN_MONTHS), DEVELOPMENT_END)


def entries_in(signals: pd.DataFrame, period: Period) -> pd.DataFrame:
    """Signals early enough for their trades to finish inside the period."""
    times = signals.index
    return signals[(times >= period.start) & (times < period.end - MARGIN)]


# --- filters -----------------------------------------------------------------------


def has_funding(signals: pd.DataFrame) -> pd.Series:
    columns = ["funding_8h", "funding_above", "funding_below"]
    return signals[columns].notna().all(axis=1)


def has_oi(signals: pd.DataFrame) -> pd.Series:
    return (signals["oi_status"] == STATUS_CODES["ok"]) & signals["oi_change_4h"].notna()


def apply_filter(signals: pd.DataFrame, strategy: str, chosen: Filter) -> pd.DataFrame:
    """If an input is missing or blocked, only that filter is skipped."""
    keep = pd.Series(True, index=signals.index)
    if chosen in (Filter.FUNDING, Filter.BOTH):
        rate = signals["funding_8h"]
        crowded_long = (rate > 0) & (signals["funding_above"] >= EXTREME_FUNDING)
        crowded_short = (rate < 0) & (signals["funding_below"] >= EXTREME_FUNDING)
        reject = ((signals["direction"] == LONG) & crowded_long) | (
            (signals["direction"] == SHORT) & crowded_short
        )
        keep &= ~(has_funding(signals) & reject)
    if chosen in (Filter.OI, Filter.BOTH):
        change = signals["oi_change_4h"]
        # Breakouts need rising OI. Pullbacks and failed breakouts need falling OI.
        passes = change > 0 if strategy.startswith("B-") else change < 0
        keep &= ~has_oi(signals) | passes
    return signals[keep]


# --- choosing and testing -------------------------------------------------------------

# Narrows one coin's signals, for example with a filter. It gets the coin's name.
Select = Callable[[str, pd.DataFrame], pd.DataFrame]


def keep_all(_: str, signals: pd.DataFrame) -> pd.DataFrame:
    return signals


def train_score(
    data: Dataset,
    strategy: Strategy,
    variant: Variant,
    train: Period,
    config: BacktestConfig,
    select: Select = keep_all,
) -> TrainScore:
    signals = {
        coin: entries_in(select(coin, table), train)
        for coin, table in data.signals(strategy.name, variant.rule).items()
    }
    result = run_backtest(
        signals,
        data.markets,
        config,
        RunOptions(
            target_r=variant.target_r,
            time_stop=strategy.time_stop,
            entry_start=train.start,
            entry_end=train.end - MARGIN,
            curve=False,
        ),
    )
    # A trade that isn't settled in time would use data from the test period.
    late = [t for t in result.trades if data.times[t.settled_row] > train.end]
    if late:
        raise RuntimeError(f"{len(late)} training trades finish after the training period")
    count = len(result.trades)
    average = sum(t.r for t in result.trades) / count if count else None
    return TrainScore(variant.name, count, average, _breakdown(result.trades))


def _breakdown(trades: Sequence[Trade]) -> Breakdown | None:
    if not trades:
        return None
    count = len(trades)
    return Breakdown(
        gross_r=sum(t.gross_r for t in trades) / count,
        slippage_r=sum(t.slippage / t.entry.risk for t in trades) / count,
        fees_r=sum(t.fees / t.entry.risk for t in trades) / count,
        funding_r=sum(t.funding / t.entry.risk for t in trades) / count,
        highest_slippage=max(t.highest_slippage for t in trades),
    )


def choose(strategy: Strategy, scores: Sequence[TrainScore]) -> Variant | None:
    """The best result above 0 with enough trades. Ties go to the earlier variant.

    This uses only the net result and number of trades, never the breakdown.
    """
    best: tuple[float, Variant] | None = None
    for variant, score in zip(strategy.variants, scores, strict=True):
        if score.variant != variant.name:
            raise ValueError("scores must be in variant order")
        value = score.expectancy_r
        if score.trades < MIN_TRAIN_TRADES or value is None or value <= 0:
            continue
        if best is None or value > best[0]:
            best = (value, variant)
    return best[1] if best else None


def chosen_signals(
    data: Dataset,
    strategy: Strategy,
    choices: Sequence[FoldChoice],
    select: Select = keep_all,
) -> dict[str, pd.DataFrame]:
    """Each fold's test signals from its chosen variant, with that variant's target."""
    parts: dict[str, list[pd.DataFrame]] = {coin: [] for coin in data.coins}
    for choice in choices:
        if choice.chosen is None:
            continue
        for coin, table in data.signals(strategy.name, choice.chosen.rule).items():
            found = entries_in(select(coin, table), choice.fold.test)
            if len(found):
                parts[coin].append(found.assign(target_r=choice.chosen.target_r))
    return {coin: pd.concat(found) for coin, found in parts.items() if found}


def run_test(
    data: Dataset,
    strategy: Strategy,
    signals: Mapping[str, pd.DataFrame],
    folds: Sequence[Fold],
    config: BacktestConfig,
    *,
    entry_delay_bars: int = 0,
    portfolio: bool = True,
) -> BacktestResult:
    """One continuous portfolio across every test period. Equity carries over."""
    options = RunOptions(
        target_r=strategy.variants[0].target_r,  # replaced by each signal's own target
        time_stop=strategy.time_stop,
        entry_start=folds[0].test.start,
        entry_end=folds[-1].test.end,
        entry_delay_bars=entry_delay_bars,
        portfolio=portfolio,
    )
    if any("target_r" not in table for table in signals.values()):
        raise ValueError("every signal needs its chosen target")
    result = run_backtest(signals, data.markets, config, options)
    for trade in result.trades:
        fold = next(f for f in folds if f.test.start <= trade.entry_time < f.test.end)
        if data.times[trade.settled_row] > fold.test.end:
            raise RuntimeError(f"a trade finishes after test period {fold.name}")
    # The grid has years of warm-up and later data, so keep only the test periods.
    start, end = folds[0].test.start, folds[-1].test.end
    equity = result.equity
    return replace(result, equity=equity[(equity.index >= start) & (equity.index <= end)])
