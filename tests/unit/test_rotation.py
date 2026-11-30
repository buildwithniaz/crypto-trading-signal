"""The H2 portfolio engine, calculated by hand, and no use of later information."""

import numpy as np
import pandas as pd
import pytest
from test_backtest import COSTLY, FREE

from signalbot.backtest.costs import fill_slippage
from signalbot.backtest.market import CoinMarket, build_market
from signalbot.backtest.rotation import RotationResult, run_rotation
from signalbot.features.timeframes import BAR
from signalbot.marketdata.funding import FundingHistory, empty_funding

START = pd.Timestamp("2024-01-01", tz="UTC")
GRID = pd.date_range(START, periods=12 * 96 + 1, freq=BAR)
S, END = 96, 10 * 96  # after a day of volume history, for 9 days
MONEY = 10_000.0
KEEP = 0.995  # the share of each target that's invested
LONG = {"A": 1.0}
PAIR = {"A": 0.5, "B": -0.5}


def frame(changes: dict[int, float] | None = None, volume: float = 1e6) -> pd.DataFrame:
    """100 until each change, which starts at that bar's open and stays."""
    price = np.full(len(GRID), 100.0)
    for row, value in sorted((changes or {}).items()):
        price[row:] = value
    table = pd.DataFrame({name: price for name in ("open", "high", "low", "close")}, index=GRID)
    table["volume"] = volume
    table["true_range"] = 0.0
    table["atr14"] = 1.0
    return table


def coin(
    name: str = "A",
    changes: dict[int, float] | None = None,
    rates: dict[int, float] | None = None,
    stopped: range | None = None,
    volume: float = 1e6,
    gaps: tuple[tuple[int, int], ...] = (),
) -> CoinMarket:
    table = frame(changes, volume)
    if stopped is not None:
        table.iloc[list(stopped), table.columns.get_loc("volume")] = 0.0
    funding = empty_funding()
    if rates:
        index = pd.DatetimeIndex([GRID[row] for row in rates])
        found = tuple((GRID[a], GRID[b]) for a, b in gaps)
        funding = FundingHistory(pd.Series(list(rates.values()), index=index), found)
    return build_market(name, table, funding, GRID)


def run(
    plan: dict[int, dict[str, float]],
    *coins: CoinMarket,
    config=FREE,  # noqa: ANN001
    long_only: bool = False,
    end: int = END,
    **options,  # noqa: ANN003
) -> RotationResult:
    return run_rotation(
        plan, {c.symbol: c for c in coins}, config, S, end, long_only=long_only, **options
    )


# --- profit and costs -----------------------------------------------------------------------


def test_profit_for_longs_and_shorts() -> None:
    result = run({S: PAIR}, coin("A", {300: 110.0}), coin("B", {500: 90.0}))
    each = 0.5 * MONEY * KEEP
    assert result.equity[0] == MONEY
    assert result.equity[300 - S - 1] == MONEY
    assert result.equity[300 - S] == pytest.approx(MONEY + 0.1 * each)
    assert result.equity[-1] == pytest.approx(MONEY + 0.2 * each)
    assert result.daily.coins["A"].sum() == pytest.approx(0.1 * each)
    assert result.daily.coins["B"].sum() == pytest.approx(0.1 * each)
    assert (result.orders, result.rebalances) == (4, 1)
    loss = run({S: PAIR}, coin("A", {300: 90.0}), coin("B", {500: 110.0}))
    assert loss.equity[-1] == pytest.approx(MONEY - 0.2 * each)


@pytest.mark.parametrize("side", [1.0, -1.0])
def test_fees_and_slippage_by_hand(side: float) -> None:
    config = FREE.model_copy(update={"taker_fee": 0.001, "slippage_base": 0.002})
    result = run({S: {"A": side}}, coin("A"), config=config)
    quantity = MONEY * KEEP / 100
    slippage = 2 * quantity * 0.2
    fees = 0.001 * quantity * (100.2 + 99.8)
    assert result.daily.slippage.sum() == pytest.approx(slippage)
    assert result.daily.fees.sum() == pytest.approx(fees)
    assert result.equity[-1] == pytest.approx(MONEY - slippage - fees)
    assert result.highest_slippage == pytest.approx(0.002)
    assert result.turnover == pytest.approx(2 * KEEP, rel=0.01)


def test_fills_use_the_shared_slippage_model() -> None:
    market = coin("A", volume=5e4)
    result = run({S: LONG}, market, config=COSTLY)
    value = MONEY * KEEP
    entry = fill_slippage(COSTLY, market, S + 1, value)
    assert result.daily.slippage[0] == pytest.approx(value * entry)
    assert entry > COSTLY.slippage_base
    double = COSTLY.model_copy(update={"slippage_multiplier": 2.0})
    more = run({S: LONG}, market, config=double)
    assert more.daily.slippage[0] == pytest.approx(2 * value * entry)


def test_orders_fill_at_the_next_open_or_one_bar_later_if_delayed() -> None:
    jump = coin("A", {S + 1: 110.0, S + 2: 121.0})
    # The size uses the decision's close of 100, and the fill is at the next open.
    quantity = MONEY * KEEP / 100
    now = run({S: {"A": 0.5}}, jump)
    assert now.equity[-1] == pytest.approx(MONEY + 0.5 * quantity * 11)
    later = run({S: {"A": 0.5}}, jump, delay_bars=1)
    assert later.equity[-1] == pytest.approx(MONEY)
    assert later.equity[2] == pytest.approx(MONEY)
    # The same target size, even though the price changed before it filled.
    falling = coin("A", {S + 1: 110.0, 500: 111.0})
    delayed = run({S: {"A": 0.5}}, falling, delay_bars=1)
    assert delayed.equity[-1] == pytest.approx(MONEY + 0.5 * quantity)


def test_daily_parts_add_up_and_active_days_are_counted() -> None:
    markets = [
        coin("A", {300: 110.0, 700: 95.0}, {row: 0.001 for row in range(0, END + 1, 32)}),
        coin("B", {400: 90.0}, {row: -0.002 for row in range(0, END + 1, 32)}),
        coin("C", {600: 130.0}),
    ]
    plan = {S: PAIR, S + 96 * 3: {}, S + 96 * 5: {"C": 0.5, "A": -0.5}}
    result = run(plan, *markets, config=COSTLY)
    daily = result.daily
    assert daily.net.sum() == pytest.approx(result.equity[-1] - MONEY)
    np.testing.assert_allclose(sum(daily.coins.values()), daily.net, atol=1e-8)
    np.testing.assert_allclose(daily.start_equity + daily.net, result.equity[96::96])
    assert daily.active.tolist() == [True] * 3 + [False] * 2 + [True] * 4
    # It closes at a settlement, so funding can only cost more.
    assert daily.funding[3] < 0
    costs = daily.slippage[3] + daily.fees[3] - daily.funding[3]
    assert daily.net[3] == pytest.approx(-costs)
    assert daily.net[4] == 0
    np.testing.assert_allclose(
        daily.before_costs, daily.returns + daily.share(daily.slippage + daily.fees)
    )
    fast = run(plan, *markets, config=COSTLY, curve=False)
    np.testing.assert_allclose(fast.equity, result.equity[::96], rtol=1e-13)
    np.testing.assert_allclose(fast.daily.net, daily.net, atol=1e-8)
    np.testing.assert_allclose(fast.daily.funding, daily.funding, atol=1e-8)
    np.testing.assert_array_equal(fast.daily.active, daily.active)


def test_each_period_starts_and_ends_with_no_positions_and_equity_carries_over() -> None:
    market = coin("A", {300: 110.0, 800: 200.0})
    first = run({S: LONG}, market, end=S + 3 * 96)
    # Nothing after the period's end can affect it.
    assert first.equity[-1] == pytest.approx(MONEY * (1 + 0.1 * KEEP))
    changed = run({S: LONG}, coin("A", {300: 110.0, S + 3 * 96 + 1: 5.0}), end=S + 3 * 96)
    np.testing.assert_array_equal(changed.equity, first.equity)
    second = run_rotation(
        {S + 3 * 96: LONG}, {"A": market}, FREE, S + 3 * 96, END, long_only=True,
        equity=float(first.equity[-1]),
    )  # fmt: skip
    assert second.equity[0] == first.equity[-1]
    costs = run({S: LONG}, coin("A"), config=COSTLY)
    assert costs.orders == 2  # the final close is a normal order
    assert costs.daily.fees[-1] > 0 and costs.daily.slippage[-1] > 0


def test_later_prices_never_change_earlier_equity_or_orders() -> None:
    rates = {row: 0.003 for row in range(0, END + 1, 32)}
    plan = {S: PAIR, 400: {"A": -0.5, "B": 0.5}, 700: PAIR}
    base = run(plan, coin("A", {300: 120.0}, rates), coin("B"), config=COSTLY)
    for cutoff in (350, 400, 401, 416, 700):
        # A change at bar `cutoff + 1` isn't known at row `cutoff`.
        other = run(
            plan, coin("A", {300: 120.0, cutoff + 1: 60.0}, rates),
            coin("B", {cutoff + 1: 150.0}), config=COSTLY,
        )  # fmt: skip
        np.testing.assert_array_equal(
            other.equity[: cutoff - S + 1], base.equity[: cutoff - S + 1]
        )
        assert other.equity[cutoff - S + 1] != base.equity[cutoff - S + 1]


# --- order rules ---------------------------------------------------------------------------------


def test_the_volume_limit_shrinks_every_target_together() -> None:
    # 5% of $40,000 of median volume is $2,000, but the target is $4,975.
    thin = coin("B", volume=400.0)
    result = run({S: PAIR}, coin("A", {300: 110.0}), thin)
    assert result.daily.coins["A"].sum() == pytest.approx(0.1 * 2_000)
    assert result.flags == {"all targets made smaller by the volume limit": 1}
    assert result.highest_exposure == pytest.approx(4_200 / 10_200, rel=1e-3)
    # Keeping what it already holds isn't limited, only adding more.
    twice = run({S: PAIR, 500: PAIR}, coin("A", {600: 110.0}), thin)
    assert twice.daily.coins["A"].sum() == pytest.approx(0.1 * 4_000)
    # Changing sides isn't limited while closing, but the new side is.
    flipped = run({S: PAIR, 500: {"A": -0.5, "B": 0.5}}, coin("A", {600: 110.0}), thin)
    assert flipped.daily.coins["A"].sum() == pytest.approx(-0.1 * 2_000)
    # Closing is never limited, even when almost nothing trades.
    stopped = run({S: PAIR, 500: {}}, coin("A"), thin)
    assert stopped.daily.active.sum() == 5


def test_a_coin_without_known_volume_is_refused() -> None:
    early = {name: coin(name) for name in "AB"}
    with pytest.raises(ValueError, match="known volume"):
        run_rotation({0: PAIR}, early, FREE, 0, 96, long_only=False)


def test_small_changes_are_skipped_but_closing_is_not() -> None:
    plan = {S: {"A": 0.5}, 400: {"A": 0.5005}}
    result = run(plan, coin("A", volume=1e6))
    assert result.skipped == {"change under the minimum order": 1}
    assert result.orders == 2
    tiny = run({S: {"A": 0.5}, 400: {}}, coin("A", {300: 0.1}))
    assert tiny.orders == 2  # worth about $5, but it's still closed
    assert not tiny.daily.active[-1]


def test_orders_need_trading_and_closes_wait_for_it() -> None:
    stopped = coin("A", {420: 90.0, 440: 80.0}, stopped=range(401, 421))
    result = run({S: {"A": 0.5}, 400: {}}, stopped)
    # It closes at the first open after trading starts again.
    assert result.flags == {"waited for trading before closing": 1}
    assert result.equity[-1] == pytest.approx(MONEY - 0.1 * 0.5 * MONEY * KEEP)
    # A new position isn't opened late.
    missed = run({400: {"A": 0.5}}, stopped)
    assert (missed.orders, missed.skipped) == (0, {"no trading at the order": 1})
    # If the next decision still wants it, it's kept.
    kept = run({S: {"A": 0.5}, 400: {}, 410: {"A": 0.5}}, stopped)
    assert kept.equity[-1] == pytest.approx(MONEY - 0.2 * 0.5 * MONEY * KEEP)


def test_after_24_hours_without_trading_it_closes_at_three_times_the_slippage() -> None:
    config = FREE.model_copy(update={"slippage_base": 0.01})
    market = coin("A", {520: 50.0}, stopped=range(401, 520))
    result = run({S: {"A": 0.5}}, market, config=config)
    quantity = 0.5 * MONEY * KEEP / 100
    # The last traded price is 100. Buying cost 1%, and closing costs 3%.
    assert result.equity[-1] == pytest.approx(MONEY - quantity * 4)
    assert result.flags == {"trading stopped": 1}
    # The 96th bar without trading is row 496. Nobody could know before then.
    assert result.equity[496 - S] == pytest.approx(MONEY - quantity)
    assert result.equity[497 - S] == pytest.approx(MONEY - quantity * 4)
    shorter = run({S: {"A": 0.5}}, coin("A", stopped=range(401, 496)), config=config)
    assert shorter.flags == {}
    at_end = run({S: {"A": 0.5}}, coin("A", stopped=range(END - 5, len(GRID))), config=config)
    assert at_end.flags == {"not trading at the end of the period": 1}
    assert at_end.equity[-1] == pytest.approx(MONEY - quantity * 4)


# --- funding -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("side", [1.0, -1.0])
def test_open_positions_pay_or_receive_funding(side: float) -> None:
    value = MONEY * KEEP * 0.5
    result = run({S: {"A": 0.5 * side}}, coin("A", rates={300: 0.01, 310: -0.004}))
    assert result.daily.funding.sum() == pytest.approx(-side * 0.006 * value)
    assert result.daily.net.sum() == pytest.approx(-side * 0.006 * value)
    # Known at row 300, so equity only includes it from the next row.
    assert result.equity[300 - S] == MONEY
    assert result.equity[301 - S] == pytest.approx(MONEY - side * 0.01 * value)


@pytest.mark.parametrize("rate", [0.01, -0.01])
def test_trading_at_a_settlement_uses_the_worse_size_and_never_gets_paid(rate: float) -> None:
    value = MONEY * KEEP
    market = coin("A", rates={400: rate})
    paid = abs(rate) * value

    def funding(plan: dict[int, dict[str, float]]) -> float:
        return float(run(plan, market).daily.funding.sum())

    # Positive rates cost longs, and negative rates cost shorts.
    losing, winning = (0.5, -0.5) if rate > 0 else (-0.5, 0.5)
    assert funding({400: {"A": losing}}) == pytest.approx(-0.5 * paid)  # opened
    assert funding({400: {"A": winning}}) == 0
    assert funding({S: {"A": losing}, 400: {}}) == pytest.approx(-0.5 * paid)  # closed
    assert funding({S: {"A": winning}, 400: {}}) == 0
    smaller = funding({S: {"A": losing}, 400: {"A": losing / 2}})
    assert smaller == pytest.approx(-0.5 * paid)
    larger = funding({S: {"A": losing}, 400: {"A": losing * 1.5}})
    assert larger == pytest.approx(-0.75 * paid)
    assert funding({S: {"A": winning}, 400: {"A": winning / 2}}) == 0
    for first, second in ((winning, losing), (losing, winning)):
        flipped = funding({S: {"A": first}, 400: {"A": second}})
        assert flipped == pytest.approx(-0.5 * paid)
    # Not traded, so it can be paid.
    assert funding({S: {"A": winning}}) == pytest.approx(0.5 * paid)


@pytest.mark.parametrize("rate", [0.01, -0.01])
def test_the_first_and_last_rows_also_never_get_paid(rate: float) -> None:
    market = coin("A", rates={S: rate, END: rate})
    for side in (1.0, -1.0):
        result = run({S: {"A": 0.5 * side}}, market)
        cost = 2 * 0.01 * 0.5 * MONEY * KEEP if side * rate > 0 else 0
        assert result.daily.funding.sum() == pytest.approx(-cost)


def test_missing_funding_costs_the_larger_nearby_rate_for_any_overlap() -> None:
    rates = {300: 0.001, 364: -0.004}
    market = coin("A", {320: 110.0}, rates, gaps=((300, 364),))
    assert market.funding_gaps == ((300, 364, 0.004),)

    def result(plan: dict[int, dict[str, float]], end: int = END) -> RotationResult:
        return run(plan, market, end=end)

    flag = {"missing funding, cautious cost used": 1}
    for side in (1.0, -1.0):
        quantity = 0.5 * MONEY * KEEP / 100
        # Charged on its largest value, which was after the price rose.
        found = result({S: {"A": 0.5 * side}, 340: {}})
        assert found.flags == flag
        # The recorded settlement at row 300 is paid as usual.
        expected = -side * 0.001 * quantity * 100 - 0.004 * quantity * 110
        assert found.daily.funding.sum() == pytest.approx(expected)
        # It isn't charged before the gap ends, even if the position has closed.
        assert found.equity[364 - S] - found.equity[365 - S] == pytest.approx(
            0.004 * quantity * 110
        )
    assert result({S: {"A": 0.5}, 290: {}}).flags == {}
    assert result({370: {"A": 0.5}}).flags == {}
    # If the period ends first, it's charged then.
    early = coin("A", None, {280: 0.001, 400: -0.004}, gaps=((280, 400),))
    ended = run({S: {"A": 0.5}}, early, end=384)
    assert ended.flags == flag


# --- leverage and losing everything --------------------------------------------------------------------


def test_long_only_never_borrows_to_pay_funding() -> None:
    heavy = {row: 0.02 for row in range(S, END, 32)}
    markets = [coin("A", {300: 150.0}, heavy), coin("B", {500: 70.0}, heavy), coin("C")]
    plan = {S: {"A": 1 / 3, "B": 1 / 3, "C": 1 / 3}, 600: {"A": 1 / 3, "C": 1 / 3}}
    for config in (FREE, COSTLY):
        for delay in (0, 1):
            result = run(plan, *markets, config=config, long_only=True, delay_bars=delay)
            assert result.lowest_cash >= 0
            assert result.highest_exposure <= 1 + 1e-9
            assert result.flags["sold to pay a negative balance"] >= 1
    # The other version can go above 1x, and the result shows that.
    free = run({S: {"A": 1.0}}, markets[0], long_only=False)
    assert free.lowest_cash < 0 and free.highest_exposure > 1


def test_a_coin_sold_to_cover_a_shortfall_cannot_keep_that_settlements_payment() -> None:
    # A is the largest and receives $X, but C's large cost needs a sale of A.
    market = coin("A", {300: 120.0}, {400: -0.001})
    costly = coin("C", None, {400: 0.05})
    result = run({S: {"A": 0.5, "C": 0.5}}, market, costly, long_only=True)
    value = 0.5 * MONEY * KEEP
    assert result.flags["sold to pay a negative balance"] >= 1
    assert result.daily.funding.sum() == pytest.approx(-0.05 * value)
    assert result.lowest_cash >= 0
    kept = run({S: {"A": 0.5, "C": 0.5}}, market, costly, long_only=False)
    assert kept.daily.funding.sum() == pytest.approx(-0.05 * value + 0.001 * 1.2 * value)


def test_cover_waits_for_trading() -> None:
    market = coin("A", None, {400: 0.1}, stopped=range(398, 411))
    result = run({S: LONG}, market, long_only=True)
    assert result.lowest_cash < 0
    assert result.highest_exposure > 1
    assert result.flags["sold to pay a negative balance"] == 1


def test_shorts_can_go_above_1x_and_it_is_shown() -> None:
    result = run({S: PAIR}, coin("A"), coin("B", {300: 150.0}))
    each = 0.5 * MONEY * KEEP
    assert result.highest_exposure == pytest.approx(2.5 * each / (MONEY - 0.5 * each))


@pytest.mark.parametrize("curve", [True, False])
def test_losing_everything_closes_the_account_for_good(curve: bool) -> None:
    # The price falls back afterwards, which can't bring the money back.
    market = coin("A", {300: 400.0, 310: 10.0})
    result = run({S: {"A": -1.0}, 500: {"A": -1.0}}, market, curve=curve)
    if not curve:
        # Between events, daily values can miss a drop that fully recovers.
        assert not result.ruined
        market = coin("A", {300: 400.0})
        result = run({S: {"A": -1.0}, 500: {"A": -1.0}}, market, curve=False)
    assert result.ruined
    assert result.equity[-1] == 0
    assert (result.equity >= 0).all()
    assert result.daily.net.sum() == -MONEY
    lost = int(np.flatnonzero(result.daily.net)[0])
    assert result.daily.returns[lost] == -1
    assert not result.daily.returns[lost + 1 :].any()
    assert np.isfinite(result.daily.returns).all()


def test_bad_periods_and_decisions_are_refused() -> None:
    market = coin("A")
    for start, end in ((S + 1, END), (S, END - 1), (S, S)):
        with pytest.raises(ValueError, match="midnight"):
            run_rotation({}, {"A": market}, FREE, start, end, long_only=False)
    for row in (S - 1, END, END - 1):
        with pytest.raises(ValueError, match="time to fill"):
            run({row: LONG}, market)
    with pytest.raises(ValueError, match="time to fill"):
        run({END - 2: LONG}, market, delay_bars=1)
    empty = run({S: {}}, market)
    assert (empty.equity == MONEY).all()
    assert empty.daily.coins == {}
    assert not empty.daily.active.any()
