"""Metrics, calculated by hand."""

import math
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from lookahead import START
from test_backtest import FREE, make_coin

from signalbot.backtest.trade import Entry, Trade
from signalbot.regime.classifier import Regime
from signalbot.research.metrics import (
    SMALL_SAMPLE,
    Metrics,
    Period,
    by_group,
    calculate,
    exposure,
    longest_losing_streak,
    max_drawdown,
    split,
    trade_table,
    weekly_interval,
)

HOUR = pd.Timedelta(hours=1)
DAY = pd.Timedelta(days=1)
PERIOD = Period(START, START + 28 * DAY)
FLAT = pd.Series([10_000.0], index=[START])


def make_trade(
    net: float,
    start: pd.Timestamp = START,
    hours: float = 1,
    *,
    symbol: str = "A",
    direction: int = 1,
    regime: Regime = Regime.TREND_UP,
    costs: tuple[float, float, float] = (0.0, 0.0, 0.0),
    risk: float = 50.0,
    equity: float = 10_000.0,
) -> Trade:
    """A finished trade with this net result. `costs` is slippage, fees and funding."""
    slippage, fees, funding = costs
    row = int((start - START) / pd.Timedelta("15min"))
    last = row + int(hours * 4)
    entry = Entry(
        symbol, direction, start, row, 1.0, risk, 99.0, 2.0, 96, equity, {"regime": float(regime)}
    )
    return Trade(
        entry=entry, entry_time=start, exit_time=start + hours * HOUR, exit_row=last,
        settled_row=last, exit_reason="time", entry_price=100.0, entry_fill=100.0,
        exit_price=100.0, exit_fill=100.0, target=102.0,
        gross=net + slippage + fees - funding, slippage=slippage, fees=fees, entry_fee=0.0,
        funding=funding, funding_events=(), flags=(),
    )  # fmt: skip


def metrics(trades: list[Trade], period: Period = PERIOD) -> Metrics:
    return calculate(trades, FLAT, period)


def test_main_results_by_hand() -> None:
    results = [100, -50, 0, 75, -50]
    trades = [make_trade(net, START + i * DAY) for i, net in enumerate(results)]
    found = metrics(trades)
    assert found.trades == 5
    assert found.win_rate == pytest.approx(0.4)
    assert found.expectancy_r == pytest.approx((2 - 1 + 0 + 1.5 - 1) / 5)
    assert found.expectancy_percent == pytest.approx((1 - 0.5 + 0 + 0.75 - 0.5) / 5)
    assert found.profit_factor == pytest.approx(1.75 / 1.0)
    assert found.longest_losing_streak == 2
    assert found.small_sample


def test_costs_add_up_from_gross_to_net() -> None:
    found = metrics([make_trade(40, costs=(5.0, 10.0, -2.5)), make_trade(-60, costs=(5.0, 10.0, 7.5))])
    assert found.slippage_r == pytest.approx(0.1)
    assert found.fees_r == pytest.approx(0.2)
    assert found.funding_r == pytest.approx(0.05)
    assert found.average_gross_r == pytest.approx(
        found.expectancy_r + found.slippage_r + found.fees_r - found.funding_r
    )


def test_profit_factor_uses_each_trades_share_of_equity() -> None:
    # 1% of 10,000, then -1% of 20,000. In dollars, that would be 0.5.
    found = metrics([make_trade(100), make_trade(-200, equity=20_000)])
    assert found.profit_factor == pytest.approx(1.0)


def test_weeks_without_trades_count_in_the_frequency() -> None:
    trades = [make_trade(10, START + i * HOUR) for i in range(6)]  # all in one day
    assert metrics(trades).trades_per_week == pytest.approx(6 / 4)
    assert metrics([]).trades_per_week == 0
    ten_days = Period(START, START + 10 * DAY)
    assert metrics(trades, ten_days).trades_per_week == pytest.approx(6 / (10 / 7))


def test_only_entries_in_the_period_count() -> None:
    times = [START - HOUR, START, PERIOD.end - HOUR, PERIOD.end]
    assert metrics([make_trade(10, time) for time in times]).trades == 2


def test_no_trades_is_not_the_same_as_zero() -> None:
    found = metrics([])
    assert (found.trades, found.trades_per_week, found.exposure) == (0, 0, 0)
    for name in (
        "win_rate", "average_gross_r", "expectancy_r", "expectancy_percent", "profit_factor",
        "max_drawdown", "slippage_r", "fees_r", "funding_r", "interval",
    ):  # fmt: skip
        assert getattr(found, name) is None, name


def test_profit_factor_without_losses_is_undefined() -> None:
    assert metrics([make_trade(10), make_trade(0)]).profit_factor is None
    assert metrics([make_trade(-10)]).profit_factor == 0


def test_sample_size_limit() -> None:
    trades = [make_trade(10)] * SMALL_SAMPLE
    assert not metrics(trades).small_sample
    assert metrics(trades[1:]).small_sample


def test_max_drawdown_uses_the_highest_point_so_far() -> None:
    assert max_drawdown(pd.Series([100, 120, 90, 130, 117])) == pytest.approx(0.25)
    assert max_drawdown(pd.Series([100, 110])) == 0
    assert max_drawdown(pd.Series(dtype=float)) == 0


def test_losing_streak_follows_exit_order() -> None:
    assert longest_losing_streak([True, False, False, True, False]) == 2
    assert longest_losing_streak([]) == 0
    # The first trade to enter is the last to exit, so the losses are in a row.
    trades = [
        make_trade(50, START, 48),
        make_trade(-50, START + HOUR),
        make_trade(-50, START + 4 * HOUR),
    ]
    assert list(trade_table(trades)["r"]) == [-1, -1, 1]
    between = [make_trade(-50, START, 1), make_trade(50, START + HOUR, 1),
               make_trade(-50, START + 2 * HOUR, 1)]  # fmt: skip
    assert metrics(trades).longest_losing_streak == 2
    assert metrics(between).longest_losing_streak == 1


def test_exposure_counts_overlaps_once_and_stops_at_the_end() -> None:
    period = Period(START, START + 100 * HOUR)
    trades = [
        make_trade(1, START, 10),
        make_trade(1, START + 5 * HOUR, 10),  # overlaps the first by 5 hours
        make_trade(1, START + 6 * HOUR, 1),  # inside another trade
        make_trade(1, START + 90 * HOUR, 20),  # 10 hours are after the end
    ]
    assert exposure(trade_table(trades), period) == pytest.approx(0.25)


# --- 95% range -------------------------------------------------------------------


def weekly(results: dict[int, list[float]]) -> pd.DataFrame:
    return trade_table(
        make_trade(50 * r, START + week * 7 * DAY + i * HOUR)
        for week, values in results.items()
        for i, r in enumerate(values)
    )


def test_interval_is_repeatable_and_includes_the_average() -> None:
    random = np.random.default_rng(1)
    period = Period(START, START + 40 * 7 * DAY)
    table = weekly({week: list(random.normal(0.1, 1, 5)) for week in range(40)})
    first = weekly_interval(table, period)
    assert first == weekly_interval(table, period)
    assert first[0] < table["r"].mean() < first[1]


def test_weeks_stay_together() -> None:
    """Trades that move together give much less evidence than separate ones."""
    period = Period(START, START + 40 * 7 * DAY)
    same_week = weekly({w: [1.0 if w % 2 else -1.0] * 10 for w in range(40)})
    mixed = weekly({w: [1.0, -1.0] * 5 for w in range(40)})
    wide, narrow = weekly_interval(same_week, period), weekly_interval(mixed, period)
    assert wide[1] - wide[0] > 0.5
    assert narrow == (0, 0)


def test_interval_needs_trades_in_two_weeks() -> None:
    one_week = weekly({0: [1.0, -1.0]})
    assert weekly_interval(one_week, PERIOD) is None
    assert weekly_interval(one_week, Period(START, START + 7 * DAY)) is None
    assert weekly_interval(weekly({0: [1.0]}), PERIOD) is None
    assert weekly_interval(weekly({0: [1.0], 3: [1.0]}), PERIOD) == (1, 1)


def test_partial_last_week_is_included() -> None:
    period = Period(START, START + 8 * DAY)
    assert weekly_interval(weekly({0: [1.0], 1: [1.0]}), period) == (1, 1)


# --- groups ----------------------------------------------------------------------


def test_groups() -> None:
    trades = [
        make_trade(10, symbol="B", direction=-1, regime=Regime.RANGE),
        make_trade(20, START + 370 * DAY, symbol="A"),
    ]
    assert list(split(trades, "symbol")) == ["A", "B"]
    assert list(split(trades, "direction")) == ["long", "short"]
    assert list(split(trades, "regime")) == ["RANGE", "TREND_UP"]
    assert list(split(trades, "year")) == ["2026", "2027"]
    assert split(trades, "direction")["short"] == [trades[0]]


def test_group_drawdown_uses_only_its_own_trades() -> None:
    coins = {"A": make_coin(symbol="A"), "B": make_coin(symbol="B")}
    day = Period(START, START + 2 * DAY)
    trades = [make_trade(-500, symbol="A"), make_trade(500, symbol="B")]
    found = by_group(trades, split(trades, "symbol"), coins, FREE, day)
    assert found["A"].max_drawdown == pytest.approx(0.05)
    assert found["B"].max_drawdown == 0
    with pytest.raises(ValueError, match="another run"):
        by_group(trades, {"x": [replace(trades[0])]}, coins, FREE, day)


def test_period_must_be_valid() -> None:
    with pytest.raises(ValueError, match="end after"):
        Period(START, START)
    assert not math.isnan(PERIOD.weeks) and PERIOD.weeks == 4
