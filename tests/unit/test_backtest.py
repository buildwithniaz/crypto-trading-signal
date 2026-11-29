"""Backtester results, calculated by hand, and no use of later information."""

import math
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from lookahead import START

from signalbot.backtest.costs import MAX_SLIPPAGE, expected_slippage, fill_slippage, slippage
from signalbot.backtest.engine import BacktestResult, RunOptions, run_backtest
from signalbot.backtest.market import CoinMarket, build_market
from signalbot.backtest.trade import HALT_BARS, Entry, Trade, simulate
from signalbot.config import BacktestConfig, load_config
from signalbot.marketdata.funding import FundingHistory, empty_funding
from signalbot.setups.base import LONG, SHORT

BAR = pd.Timedelta(minutes=15)
ROWS = 400
E = 200  # the entry row, after the volume history needed
BOTH = pytest.mark.parametrize("direction", [LONG, SHORT])

DEFAULT = load_config().backtest
FREE = DEFAULT.model_copy(
    update={
        "taker_fee": 0.0,
        "maker_fee": 0.0,
        "slippage_base": 0.0,
        "slippage_atr_share": 0.0,
        "slippage_impact": 0.0,
    }
)
# Normal costs, for tests whose volatile market would fail the 0.2R cost limit.
# That limit has its own test.
COSTLY = DEFAULT.model_copy(update={"max_cost_r": 1.0})
Bars = dict[int, tuple[float, float, float, float]]


def flip(price: float, direction: int) -> float:
    return price if direction == LONG else 200 - price


def make_table(
    bars: Bars | None = None, direction: int = LONG, volume: dict[int, float] | None = None
) -> pd.DataFrame:
    """Flat at 100, except for `bars`. Row r is the bar that closed at time r."""
    index = pd.date_range(START, periods=ROWS, freq="15min")
    data = np.full((ROWS, 4), 100.0)
    for row, (open_, high, low, close) in (bars or {}).items():
        if direction == SHORT:
            open_, high, low, close = 200 - open_, 200 - low, 200 - high, 200 - close
        data[row] = (open_, high, low, close)
    table = pd.DataFrame(data, columns=["open", "high", "low", "close"], index=index)
    table["volume"] = 100_000.0
    for row, value in (volume or {}).items():
        table.iloc[row, table.columns.get_loc("volume")] = value
    table["true_range"] = table["high"] - table["low"]
    table["atr14"] = 1.0
    return table


def make_coin(
    bars: Bars | None = None,
    direction: int = LONG,
    funding: FundingHistory | None = None,
    volume: dict[int, float] | None = None,
    symbol: str = "A",
) -> CoinMarket:
    table = make_table(bars, direction, volume)
    return build_market(symbol, table, funding or empty_funding(), table.index)


def trade(
    coin: CoinMarket, direction: int = LONG, config: BacktestConfig = FREE, **changes
) -> Trade:
    """Entry at 100 with a stop at 99 and a target at 102, if costs are off."""
    values = {
        "symbol": coin.symbol, "direction": direction, "signal_time": coin.times[E], "row": E,
        "quantity": 10.0, "risk": 10.0, "stop": flip(99, direction), "target_r": 2.0,
        "time_stop_bars": 96, "equity": 10_000.0,
    }  # fmt: skip
    return simulate(config, coin, Entry(**(values | changes)))


# --- exits ---------------------------------------------------------------------


@BOTH
def test_entry_is_at_the_next_open(direction: int) -> None:
    coin = make_coin({E: (90, 90, 90, 90), E + 1: (100.5, 100.5, 100.5, 100.5)}, direction)
    result = trade(coin, direction)
    assert result.entry_price == flip(100.5, direction)
    assert result.entry_time == coin.times[E]
    assert result.target == pytest.approx(flip(103.5, direction))


@BOTH
def test_target_and_stop(direction: int) -> None:
    result = trade(make_coin({E + 3: (100, 102, 100, 100)}, direction), direction)
    assert (result.exit_reason, result.exit_row, result.r) == ("target", E + 3, pytest.approx(2))
    result = trade(make_coin({E + 3: (100, 100, 99, 100)}, direction), direction)
    assert (result.exit_reason, result.exit_row, result.r) == ("stop", E + 3, pytest.approx(-1))


@BOTH
def test_stop_and_target_are_active_in_the_entry_bar(direction: int) -> None:
    assert trade(make_coin({E + 1: (100, 100, 98, 100)}, direction), direction).exit_row == E + 1
    assert trade(make_coin({E + 1: (100, 103, 100, 100)}, direction), direction).exit_row == E + 1


@BOTH
def test_stop_comes_first_if_one_bar_reaches_both(direction: int) -> None:
    result = trade(make_coin({E + 2: (100, 105, 95, 100)}, direction), direction)
    assert (result.exit_reason, result.r) == ("stop", pytest.approx(-1))
    assert result.flags == ("stop and target in one bar",)


@BOTH
def test_gap_past_the_stop_uses_the_worse_open(direction: int) -> None:
    result = trade(make_coin({E + 2: (97, 103, 96, 100)}, direction), direction)
    assert result.exit_price == flip(97, direction)
    assert (result.exit_reason, result.r) == ("stop", pytest.approx(-3))


@BOTH
def test_gap_past_the_target_is_not_filled_better_than_the_target(direction: int) -> None:
    result = trade(make_coin({E + 2: (110, 111, 109, 110)}, direction), direction)
    assert (result.exit_reason, result.r) == ("target", pytest.approx(2))


@BOTH
def test_time_stop_exits_at_the_open(direction: int) -> None:
    bars: Bars = {E + 9: (100.5, 103, 98, 100)}
    result = trade(make_coin(bars, direction), direction, time_stop_bars=8)
    assert (result.exit_reason, result.r) == ("time", pytest.approx(0.5))
    assert (result.exit_row, result.settled_row) == (E + 8, E + 9)


@BOTH
def test_maker_targets_must_trade_past_the_price(direction: int) -> None:
    maker = DEFAULT.model_copy(update={"targets_use_maker": True, "taker_fee": 0.0})
    quiet = maker.model_copy(
        update={"slippage_base": 0.0, "slippage_atr_share": 0.0, "slippage_impact": 0.0}
    )
    touch = trade(make_coin({E + 2: (100, 102, 100, 100)}, direction), direction, quiet)
    assert touch.exit_reason == "time"
    past = trade(make_coin({E + 2: (100, 102.01, 100, 100)}, direction), direction, quiet)
    assert past.exit_reason == "target"
    assert past.fees == pytest.approx(10 * flip(102, direction) * 0.0002)


# --- no trading ----------------------------------------------------------------


@BOTH
def test_no_exit_on_a_bar_without_volume(direction: int) -> None:
    bars: Bars = {E + 2: (100, 100, 90, 100), E + 3: (98, 98, 98, 98)}
    result = trade(make_coin(bars, direction, volume={E + 2: 0.0}), direction)
    assert (result.exit_row, result.r) == (E + 3, pytest.approx(-2))


def test_halted_coin_closes_after_24_hours_with_extra_slippage() -> None:
    volume = {row: 0.0 for row in range(E + 6, ROWS)}
    coin = make_coin({E + 5: (100, 100, 99.5, 99.5)}, volume=volume)
    result = trade(coin, config=DEFAULT, time_stop_bars=8)
    # It can't close at its time stop, because nothing is trading.
    assert (result.exit_reason, result.exit_row) == ("halted", E + 5 + HALT_BARS)
    assert result.exit_price == 99.5
    assert result.flags == ("trading stopped",)
    normal = fill_slippage(DEFAULT, coin, E + 5, 10 * 99.5)
    assert result.exit_fill == pytest.approx(99.5 * (1 - 3 * normal))


def test_coin_that_trades_again_is_not_treated_as_delisted() -> None:
    volume = {row: 0.0 for row in range(E + 6, E + 5 + HALT_BARS)}
    coin = make_coin({E + 5 + HALT_BARS: (99.2, 99.2, 99.2, 99.2)}, volume=volume)
    result = trade(coin, time_stop_bars=8)
    assert (result.exit_reason, result.exit_price) == ("time", 99.2)


def test_trade_still_open_when_the_data_ends_is_flagged() -> None:
    result = trade(make_coin(), time_stop_bars=10_000)
    assert (result.exit_reason, result.flags) == ("end_of_data", ("data ended",))


# --- costs ---------------------------------------------------------------------


def test_slippage_formula_by_hand() -> None:
    # 1 bp + 5% of 1% + 1% x sqrt(2,500 / 1,000,000)
    expected = 0.0001 + 0.0005 + 0.01 * 0.05
    assert slippage(DEFAULT, 0.01, 1_000_000, 2_500) == pytest.approx(expected)


def test_slippage_rises_with_volatility_size_and_low_volume() -> None:
    base = slippage(DEFAULT, 0.01, 1_000_000, 2_500)
    assert slippage(DEFAULT, 0.02, 1_000_000, 2_500) > base
    assert slippage(DEFAULT, 0.01, 100_000, 2_500) > base
    assert slippage(DEFAULT, 0.01, 1_000_000, 5_000) > base
    for atr, volume in ((0.01, 0), (0.01, math.nan), (math.nan, 1e6), (100.0, 1.0)):
        assert slippage(DEFAULT, atr, volume, 2_500) == MAX_SLIPPAGE


def test_fills_use_the_worse_conditions_but_decisions_use_only_earlier_ones() -> None:
    normal, wild = make_coin(), make_coin({E + 1: (100, 110, 95, 100)}, volume={E + 1: 50.0})
    assert expected_slippage(DEFAULT, normal, E, 1_000) == expected_slippage(
        DEFAULT, wild, E, 1_000
    )
    close_volume = (110 + 95 + 100) / 3 * 50
    expected = slippage(DEFAULT, 0.15, close_volume, 1_000)
    assert fill_slippage(DEFAULT, wild, E + 1, 1_000) == pytest.approx(expected)
    # A calmer, busier bar doesn't make the fill cheaper.
    busy = make_coin(volume={E + 1: 1e12})
    assert fill_slippage(DEFAULT, busy, E + 1, 1_000) == pytest.approx(
        expected_slippage(DEFAULT, busy, E, 1_000)
    )


def test_stress_multiplier_changes_fills_but_not_decisions() -> None:
    coin = make_coin()
    stress = DEFAULT.model_copy(update={"slippage_multiplier": 3.0})
    assert fill_slippage(stress, coin, E + 1, 1_000) == pytest.approx(
        3 * fill_slippage(DEFAULT, coin, E + 1, 1_000)
    )
    assert expected_slippage(stress, coin, E, 1_000) == expected_slippage(
        DEFAULT, coin, E, 1_000
    )


@BOTH
def test_net_result_by_hand(direction: int) -> None:
    # Only a fixed 10 bp of slippage, and a 5 bp fee.
    simple = FREE.model_copy(update={"slippage_base": 0.001, "taker_fee": 0.0005})
    coin = make_coin({E + 2: (100, 100, 98, 100)}, direction)
    result = trade(coin, direction, simple)
    entry_fill = 100 * (1 + direction * 0.001)
    stop = flip(99, direction)
    exit_fill = stop * (1 - direction * 0.001)
    fees = 10 * (entry_fill + exit_fill) * 0.0005
    assert result.gross == pytest.approx(-10)
    assert result.slippage == pytest.approx(1 + 10 * stop * 0.001)
    assert result.fees == pytest.approx(fees)
    assert result.net == pytest.approx(direction * 10 * (exit_fill - entry_fill) - fees)
    assert result.r == pytest.approx(result.net / 10)
    assert result.r < -1


def test_bad_entry_fill_cannot_make_the_loss_smaller_in_r() -> None:
    bars: Bars = {E + 2: (100, 100, 98, 100)}
    cheap = trade(make_coin(bars), config=DEFAULT)
    costly = trade(make_coin(bars, volume={E + 1: 1.0}), config=DEFAULT)
    assert costly.entry_fill > cheap.entry_fill
    assert costly.entry.risk == cheap.entry.risk
    assert costly.r < cheap.r


# --- funding -------------------------------------------------------------------


def funding(rates: dict[int, float], late_ms: int = 0) -> FundingHistory:
    times = pd.DatetimeIndex([START + row * BAR for row in rates])
    late = pd.Timedelta(milliseconds=late_ms)
    return FundingHistory(pd.Series(list(rates.values()), index=times + late))


@BOTH
@pytest.mark.parametrize("rate", [0.001, -0.001])
def test_funding_is_paid_or_received_while_open(direction: int, rate: float) -> None:
    coin = make_coin(funding=funding({E - 1: 1.0, E + 4: rate, E + 9: 1.0}))
    result = trade(coin, direction, time_stop_bars=8)
    assert result.funding == pytest.approx(-direction * rate * 10 * 100)
    assert result.net == pytest.approx(result.funding)


@pytest.mark.parametrize("late_ms", [0, 2, 26])
@pytest.mark.parametrize("edge", [E, E + 8], ids=["entry", "time exit"])
@pytest.mark.parametrize(("rate", "expected"), [(0.001, -1.0), (-0.001, 0.0)])
def test_settlement_at_entry_or_exit_can_only_cost(
    late_ms: int, edge: int, rate: float, expected: float
) -> None:
    coin = make_coin(funding=funding({edge: rate}, late_ms))
    assert trade(coin, time_stop_bars=8).funding == pytest.approx(expected)


@pytest.mark.parametrize(
    ("bar", "expected"),
    [
        ((100, 100, 98, 100), 1.0),  # still open at the settlement, then hits the stop
        ((97, 97, 97, 97), 0.0),  # closes at the settlement, so no payment
    ],
)
def test_settlement_at_the_start_of_the_exit_bar(bar: tuple, expected: float) -> None:
    coin = make_coin({E + 5: bar}, funding=funding({E + 4: -0.001}))
    assert trade(coin).funding == pytest.approx(expected * float(coin.open[E + 5]) / 100)


def test_settlement_at_the_end_of_the_exit_bar_does_not_count() -> None:
    coin = make_coin({E + 5: (100, 100, 98, 100)}, funding=funding({E + 5: 0.001}))
    assert trade(coin).funding == 0


@BOTH
@pytest.mark.parametrize(
    ("held", "charged"), [((E - 40, 40), False), ((E - 10, 40), True), ((E, 8), True),
                          ((E + 32, 8), False)]
)  # fmt: skip
def test_missing_settlement_always_costs_the_larger_rate(
    direction: int, held: tuple[int, int], charged: bool
) -> None:
    # Between settlements at E and E + 32, so one at E + 16 is missing.
    millisecond = pd.Timedelta(milliseconds=1)
    rates = funding({E: 0.0, E + 32: -0.003}).rates
    rates.iloc[0] = 0.0001
    gap = (START + E * BAR + millisecond, START + (E + 32) * BAR - millisecond)
    with_gap = make_coin(funding=FundingHistory(rates, (gap,)))
    without = make_coin(funding=FundingHistory(rates))
    row, bars = held
    results = [trade(c, direction, row=row, time_stop_bars=bars) for c in (with_gap, without)]
    extra = results[0].funding - results[1].funding
    assert extra == pytest.approx(-0.003 * 10 * 100 if charged else 0)
    assert bool(results[0].flags) == charged
    if charged:
        # Charging it earlier would reveal that the trade stays open.
        assert (results[0].exit_row, pytest.approx(extra)) in results[0].funding_events


# --- portfolio -----------------------------------------------------------------

OPTIONS = RunOptions(
    target_r=2.0,
    time_stop=96 * BAR,
    entry_start=START,
    entry_end=START + ROWS * BAR,
)


def signal(
    rows: list[int], direction: int = LONG, stop: float = 99.0, atr: float = 1.0
) -> pd.DataFrame:
    return pd.DataFrame(
        {"direction": float(direction), "stop": flip(stop, direction), "atr": atr},
        index=pd.DatetimeIndex([START + row * BAR for row in rows]),
    )


def run(
    signals: dict[str, pd.DataFrame],
    coins: dict[str, CoinMarket] | None = None,
    config: BacktestConfig = FREE,
    options: RunOptions = OPTIONS,
) -> BacktestResult:
    coins = coins or {symbol: make_coin(symbol=symbol) for symbol in signals}
    return run_backtest(signals, coins, config, options)


def reasons(result: BacktestResult) -> list[str]:
    return [item.reason for item in result.skipped]


def test_risk_is_half_a_percent_of_equity() -> None:
    result = run({"A": signal([E])})
    assert result.trades[0].entry.risk == pytest.approx(50)
    assert result.trades[0].entry.quantity == pytest.approx(50)


def test_size_uses_expected_slippage_and_planned_risk() -> None:
    entry = run({"A": signal([E])}, config=COSTLY).trades[0].entry
    coin = make_coin()
    share = expected_slippage(DEFAULT, coin, E, 5_000)
    assert entry.risk == pytest.approx(50)
    assert entry.quantity == pytest.approx(50 / (100 * (1 + share) - 99))


def test_position_size_is_limited_by_equity_and_volume() -> None:
    tight = signal([E], stop=99.8, atr=0.4)
    entry = run({"A": tight}).trades[0].entry
    assert entry.quantity * 100 == pytest.approx(10_000)  # 1x equity, not 25,000
    thin = make_coin(volume=dict.fromkeys(range(ROWS), 1_000.0))
    entry = run({"A": signal([E])}, {"A": thin}).trades[0].entry
    assert entry.quantity * 100 == pytest.approx(5_000)  # exactly 5% of 100,000
    thinner = make_coin(volume=dict.fromkeys(range(ROWS), 500.0))
    entry = run({"A": signal([E])}, {"A": thinner}).trades[0].entry
    assert entry.quantity * 100 == pytest.approx(2_500)
    assert entry.risk == pytest.approx(25)


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ({"volume": {E + 1: 0.0}}, "no trading at entry"),
        ({"bars": {E + 1: (98.9, 99, 98, 99)}}, "opened beyond the stop"),
        ({"bars": {E + 1: (99.4, 99.4, 99.4, 99.4)}}, "stop too close or too far"),
        ({"bars": {E + 1: (101.6, 101.6, 101.6, 101.6)}}, "stop too close or too far"),
        ({"volume": dict.fromkeys(range(E + 1), 1.0)}, "order too small"),
    ],
)
def test_entry_checks_use_the_actual_opening_price(setup: dict, reason: str) -> None:
    result = run({"A": signal([E])}, {"A": make_coin(**setup)})
    assert (result.trades, reasons(result)) == ((), [reason])


@pytest.mark.parametrize(("fee", "taken"), [(0.0009, True), (0.0011, False)])
def test_trades_with_high_expected_costs_are_skipped(fee: float, taken: bool) -> None:
    # Two fees of 0.09-0.11 on a stop 1 away, against a limit of 0.2R.
    config = FREE.model_copy(update={"taker_fee": fee})
    result = run({"A": signal([E])}, config=config)
    assert bool(result.trades) == taken
    assert reasons(result) == ([] if taken else ["costs too high"])


def test_only_one_position_per_coin_until_it_closes() -> None:
    coin = make_coin({E + 3: (100, 102, 100, 100)})
    result = run({"A": signal([E, E + 1, E + 2, E + 3])}, {"A": coin})
    assert [t.entry.row for t in result.trades] == [E, E + 3]
    assert reasons(result) == ["already in this coin"] * 2


def test_time_exit_frees_its_slot_at_the_same_time() -> None:
    options = replace(OPTIONS, time_stop=8 * BAR)
    result = run({"A": signal([E, E + 7, E + 8])}, options=options)
    assert [t.entry.row for t in result.trades] == [E, E + 8]


def test_direction_position_and_risk_limits() -> None:
    longs = {f"L{i}": signal([E]) for i in range(4)}
    shorts = {f"S{i}": signal([E], SHORT) for i in range(4)}
    coins = {s: make_coin(symbol=s) for s in [*longs, *shorts]}
    result = run(longs | shorts, coins)
    assert [t.entry.symbol for t in result.trades] == ["L0", "L1", "L2", "S0", "S1"]
    assert reasons(result) == [
        "too many positions in this direction",
        "too many positions",
        "too many positions",
    ]
    tight = FREE.model_copy(update={"max_open_risk": 0.0149})
    result = run(longs, {s: coins[s] for s in longs}, config=tight)
    assert len(result.trades) == 2
    assert reasons(result) == ["too much open risk"] * 2


def test_highest_past_volume_goes_first_then_symbol() -> None:
    names = ["A", "B", "C", "D"]
    coins = {name: make_coin(symbol=name) for name in names}
    # Busier before the entry, so it goes first.
    coins["D"] = make_coin(symbol="D", volume=dict.fromkeys(range(E + 1), 200_000.0))
    # Busier only afterwards, which must not matter.
    later = dict.fromkeys(range(E + 1, ROWS), 1e9)
    coins["C"] = make_coin(symbol="C", volume=later)
    result = run({name: signal([E]) for name in reversed(names)}, coins)
    assert [t.entry.symbol for t in result.trades] == ["D", "A", "B"]


def test_without_portfolio_limits_every_signal_uses_starting_equity() -> None:
    coins = {"A": make_coin({E + 3: (100, 100, 98, 100)})}
    options = replace(OPTIONS, portfolio=False)
    result = run({"A": signal([E, E + 1, E + 2, E + 5])}, coins, options=options)
    assert [t.entry.risk for t in result.trades] == [pytest.approx(50)] * 4


def test_delayed_entry_waits_and_checks_again() -> None:
    coin = make_coin({E + 2: (100.5, 100.5, 100.5, 100.5)})
    options = replace(OPTIONS, entry_delay_bars=1)
    result = run({"A": signal([E])}, {"A": coin}, options=options)
    assert result.trades[0].entry_time == START + (E + 1) * BAR
    assert result.trades[0].entry_price == 100.5
    gone = make_coin({E + 2: (98, 98, 98, 98)})
    result = run({"A": signal([E])}, {"A": gone}, options=options)
    assert reasons(result) == ["opened beyond the stop"]


def test_entry_window_includes_the_start_but_not_the_end() -> None:
    options = replace(
        OPTIONS, entry_start=START + E * BAR, entry_end=START + (E + 5) * BAR, portfolio=False
    )
    rows = [E - 1, E, E + 4, E + 5]
    result = run({"A": signal(rows)}, options=options)
    assert [t.entry.row for t in result.trades] == [E, E + 4]
    # With a delay, the actual entry time must be in the window.
    late = replace(options, entry_delay_bars=1)
    result = run({"A": signal(rows)}, options=late)
    assert [t.entry.row for t in result.trades] == [E, E + 1]


def test_equity_includes_open_positions_and_ends_at_the_net_total() -> None:
    bars: Bars = {E + 1: (100, 100.5, 100, 100.5), E + 2: (100.5, 102, 100, 101)}
    result = run({"A": signal([E])}, {"A": make_coin(bars)})
    assert list(result.equity.iloc[E - 1 : E + 3]) == pytest.approx(
        [10_000, 10_000, 10_025, 10_100]
    )
    coins = {name: make_coin(bars, symbol=name) for name in ("A", "B")}
    signals = {"A": signal([E, E + 20]), "B": signal([E + 1], SHORT, stop=99)}
    result = run(signals, coins, config=COSTLY)
    total = sum(t.net for t in result.trades)
    assert result.equity.iloc[-1] == pytest.approx(10_000 + total)


def test_results_affect_size_only_after_they_are_settled() -> None:
    options = replace(OPTIONS, time_stop=8 * BAR)
    # A's time exit at E + 8 has a terrible fill, shown only by the next bar's volume.
    bars: Bars = {row: (100.5,) * 4 for row in range(E + 1, ROWS)}
    bars[E + 1] = (100, 100.5, 100, 100.5)

    def risks(volume: dict[int, float]) -> list[float]:
        coins = {
            "A": make_coin(bars, volume=volume),
            "B": make_coin(symbol="B"),
            "C": make_coin(symbol="C"),
        }
        signals = {"A": signal([E]), "B": signal([E + 8]), "C": signal([E + 9])}
        result = run(signals, coins, config=COSTLY, options=options)
        assert [t.entry.symbol for t in result.trades] == ["A", "B", "C"]
        return [t.entry.risk for t in result.trades]

    normal, bad = risks({}), risks({E + 9: 1.0})
    assert bad[:2] == normal[:2]
    assert bad[2] < normal[2]


def test_one_entry_fill_does_not_change_another_at_the_same_time() -> None:
    def second(volume: dict[int, float]) -> Entry:
        coins = {"A": make_coin(volume=volume), "B": make_coin(symbol="B")}
        result = run({"A": signal([E]), "B": signal([E])}, coins, config=COSTLY)
        return result.trades[1].entry

    assert second({}) == second({E + 1: 1.0})


# --- later data ------------------------------------------------------------------


def random_tables() -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    random = np.random.default_rng(4)
    tables, signals = {}, {}
    for number in range(8):
        table = make_table()
        close = 100 * np.exp(np.cumsum(random.normal(0, 0.004, ROWS)))
        open_ = np.concatenate([[100.0], close[:-1]]) * np.exp(random.normal(0, 0.001, ROWS))
        table["open"], table["close"] = open_, close
        table["high"] = np.maximum(open_, close) * 1.002
        table["low"] = np.minimum(open_, close) * 0.998
        table["volume"] = random.lognormal(9, 1, ROWS)
        table["true_range"] = table["high"] - table["low"]
        rows = sorted(random.choice(np.arange(60, ROWS - 1), 25, replace=False))
        side = random.choice([LONG, SHORT], len(rows))
        symbol = f"C{number}"
        tables[symbol] = table
        signals[symbol] = pd.DataFrame(
            {"direction": side.astype(float), "stop": close[rows] - side, "atr": 1.0},
            index=table.index[rows],
        )
    return tables, signals


@pytest.mark.parametrize("cut", [120, 201, 287])
@pytest.mark.parametrize("options", [OPTIONS, replace(OPTIONS, entry_delay_bars=1)])
def test_later_data_never_changes_earlier_decisions(cut: int, options: RunOptions) -> None:
    options = replace(options, time_stop=20 * BAR)
    tables, signals = random_tables()
    rates = funding({row: 0.0005 * (-1) ** row for row in range(0, ROWS, 16)})

    def backtest(inputs: dict[str, pd.DataFrame], rate_history: FundingHistory):
        coins = {s: build_market(s, t, rate_history, t.index) for s, t in inputs.items()}
        return run(signals, coins, config=COSTLY, options=options)

    original = backtest(tables, rates)
    changed = {}
    for symbol, table in tables.items():
        copy = table.copy()
        prices = ["open", "high", "low", "close"]
        # Flip the path and make it ten times more volatile, with almost no volume.
        flipped = 2 * table["close"].iloc[cut] - table.iloc[cut + 1 :][prices]
        copy.loc[copy.index[cut + 1 :], prices] = flipped[["open", "low", "high", "close"]].values
        # Known at the decision time, so it must stay the same.
        copy.iloc[cut + 1, copy.columns.get_loc("open")] = table["open"].iloc[cut + 1]
        later = copy.index[cut + 1 :]
        copy.loc[later, "high"] = copy.loc[later, prices].max(axis=1)
        copy.loc[later, "low"] = copy.loc[later, prices].min(axis=1)
        copy.loc[later, "volume"] = 5.0
        copy.loc[later, ["true_range", "atr14"]] = 10.0
        changed[symbol] = copy
    late_rates = rates.rates.copy()
    late_rates[late_rates.index > START + cut * BAR] = 0.5
    result = backtest(changed, FundingHistory(late_rates))

    def decisions(found: BacktestResult) -> list[Entry]:
        return [t.entry for t in found.trades if t.entry.row <= cut]

    def finished(found: BacktestResult) -> list[Trade]:
        return [t for t in found.trades if t.settled_row <= cut]

    def early_skips(found: BacktestResult) -> list:
        return [s for s in found.skipped if s.time <= START + cut * BAR]

    assert len(finished(original)) >= 5
    assert decisions(result) == decisions(original)
    assert finished(result) == finished(original)
    assert early_skips(result) == early_skips(original)
    assert [t.exit_row for t in result.trades] != [t.exit_row for t in original.trades]


def test_grids_must_match_and_have_every_bar() -> None:
    table = make_table()
    with pytest.raises(ValueError, match="every 15 minutes"):
        build_market("A", table, empty_funding(), table.index.delete(5))
    short = build_market("B", table, empty_funding(), table.index[:-1])
    with pytest.raises(ValueError, match="same times"):
        run({"A": signal([E])}, {"A": make_coin(), "B": short})
    with pytest.raises(ValueError, match="no coins"):
        run_backtest({}, {}, FREE, OPTIONS)


def test_volume_history_before_the_grid_is_used() -> None:
    table = make_table(volume=dict.fromkeys(range(100), 5.0))
    coin = build_market("A", table, empty_funding(), table.index[100:])
    assert coin.past_volume[0] == pytest.approx(500)


def test_approved_settings() -> None:
    expected = {
        "taker_fee": 0.0005, "maker_fee": 0.0002, "targets_use_maker": False,
        "slippage_base": 0.0001, "slippage_atr_share": 0.05, "slippage_impact": 1.0,
        "slippage_multiplier": 1.0, "max_volume_share": 0.05, "max_cost_r": 0.2,
        "starting_equity": 10_000, "risk_per_trade": 0.005, "max_position_equity": 1.0,
        "min_order_value": 10, "max_positions": 5, "max_same_direction": 3,
        "max_open_risk": 0.025,
    }  # fmt: skip
    assert DEFAULT.model_dump() == expected
