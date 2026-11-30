"""H2's scores, choices, walk-forward and random portfolios."""

from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from lookahead import BAR, Market, find_lookahead, make_market
from test_backtest import COSTLY, FREE
from test_round2_trades import FOLDS, GRID, START, make_frame

from signalbot.backtest.market import build_market
from signalbot.marketdata.funding import FundingHistory
from signalbot.regime.classifier import Regime
from signalbot.research import rotation_study
from signalbot.research.dataset import CoinResearch, Dataset, build_dataset
from signalbot.research.metrics import Period
from signalbot.research.rotation_study import (
    Decision,
    RotationChoice,
    RotationScore,
    candidates,
    choose,
    decide,
    random_portfolios,
    random_weights,
    rebalance_rows,
    run_period,
    run_test,
    train_score,
)
from signalbot.setups.relative_strength import (
    ROTATIONS,
    Candidate,
    choose_weights,
    relative_strength,
)

H2A, H2B = ROTATIONS["H2a"], ROTATIONS["H2b"]
BTC = "BTC"
COINS = (BTC, *(f"C{number:02}" for number in range(19)))
LISTS = {date(2024, month, 1): COINS for month in range(1, 6)}
DAY = pd.Timedelta(days=1)


def make_data(seed: int = 0, coins: tuple[str, ...] = COINS) -> Dataset:
    found = {}
    for number, name in enumerate(coins):
        frame = make_frame(seed * 1000 + number)
        close = frame["close"]
        settled = GRID[::32]
        rates = np.random.default_rng(number).normal(0, 0.0003, len(settled))
        found[name] = CoinResearch(
            market=build_market(
                name, frame, FundingHistory(pd.Series(rates, index=settled)), GRID
            ),
            regime=np.full(len(GRID), int(Regime.RANGE)),
            longs_blocked=np.zeros(len(GRID), dtype=bool),
            eligible=np.ones(len(GRID), dtype=bool),
            atr={},
            signals={},
            returns={
                f"return_{days}d": (close / close.shift(days * 96) - 1).to_numpy()
                for days in (7, 30)
            },
        )
    return Dataset(GRID, found)


@pytest.fixture(scope="module")
def data() -> Dataset:
    return make_data()


# --- scores and choices ---------------------------------------------------------------------------


def test_variants_match_the_pre_registered_list_and_order() -> None:
    names = ["7d-top10", "7d-top20", "30d-top10", "30d-top20"]
    for strategy, long_short in ((H2A, False), (H2B, True)):
        assert [v.name for v in strategy.variants] == names
        assert [(v.days, v.top) for v in strategy.variants] == [
            (7, 10), (7, 20), (30, 10), (30, 20),
        ]  # fmt: skip
        assert strategy.long_short is long_short


def test_relative_strength_compares_growth() -> None:
    assert relative_strength(0.21, 0.10) == pytest.approx(0.10)
    assert relative_strength(-0.1, -0.1) == 0
    assert relative_strength(0.0, -0.5) == pytest.approx(1.0)
    for coin, btc in ((np.nan, 0.1), (0.1, np.nan), (0.1, -1.0)):
        assert np.isnan(relative_strength(coin, btc))


def ranked(*scores: float) -> list[Candidate]:
    return [Candidate(f"C{n}", score, n + 1) for n, score in enumerate(scores)]


def test_long_only_buys_up_to_three_coins_that_beat_btc() -> None:
    def chosen(*scores: float) -> dict[str, float]:
        return choose_weights(ranked(*scores), long_short=False)

    assert chosen(0.1, 0.4, -0.2, 0.3, 0.2) == dict.fromkeys(("C1", "C3", "C4"), 1 / 3)
    assert chosen(0.1, 0.0, -0.2) == {"C0": 1 / 3}  # the other slots stay in cash
    assert chosen(0.0, -0.1) == chosen() == {}
    # For a tie, the better watchlist rank goes first.
    assert set(chosen(0.1, 0.2, 0.1, 0.1, 0.2)) == {"C1", "C4", "C0"}


def test_long_short_uses_equal_numbers_on_both_sides() -> None:
    def chosen(*scores: float) -> dict[str, float]:
        return choose_weights(ranked(*scores), long_short=True)

    weights = chosen(0.4, 0.3, 0.2, 0.1, -0.1, -0.2, -0.3, -0.4)
    assert weights == {
        **dict.fromkeys(("C0", "C1", "C2"), 1 / 6), **dict.fromkeys(("C7", "C6", "C5"), -1 / 6),
    }  # fmt: skip
    assert chosen(0.4, 0.3, 0.2, -0.1) == {"C0": 1 / 6, "C3": -1 / 6}
    assert chosen(0.1, 0.2, -0.2, -0.1, -0.2) == {
        "C1": 1 / 6, "C0": 1 / 6, "C2": -1 / 6, "C4": -1 / 6,
    }  # fmt: skip
    assert chosen(0.4, 0.3) == chosen(-0.4) == chosen(0.0, 0.0) == {}
    assert sum(weights.values()) == pytest.approx(0)
    assert sum(abs(w) for w in weights.values()) == pytest.approx(1)


def test_each_rule_for_candidates(data: Dataset) -> None:
    row = int(GRID.get_indexer([START + 63 * DAY])[0])
    variant = H2A.variants[3]

    def found(changed: Dataset = data, longs_only: bool = True, lists=LISTS, v=variant):  # noqa: ANN001, ANN202
        return [c.symbol for c in candidates(changed, lists, v, BTC, row, longs_only=longs_only)]

    assert found() == list(COINS[1:])
    # BTC takes a rank, but it's never chosen.
    assert found(v=H2A.variants[0]) == list(COINS[1:10])
    ranks = [c.rank for c in candidates(data, LISTS, variant, BTC, row, longs_only=True)]
    assert ranks == list(range(2, 21))
    assert found(lists={date(2024, 2, 1): COINS}) == []  # March has no list

    def change(**fields) -> Dataset:  # noqa: ANN003
        coin = data.coins["C05"]
        market = {k: v for k, v in fields.items() if hasattr(coin.market, k)}
        own = {k: v for k, v in fields.items() if k not in market}
        changed = replace(coin, market=replace(coin.market, **market), **own)
        return Dataset(GRID, {**data.coins, "C05": changed})

    def at_row(values: np.ndarray, value: object) -> np.ndarray:
        values = values.copy()
        values[row] = value
        return values

    coin = data.coins["C05"]
    without = [name for name in COINS[1:] if name != "C05"]
    for regime in (Regime.UNKNOWN, Regime.CHAOS):
        for longs_only in (True, False):
            changed = change(regime=at_row(coin.regime, int(regime)))
            assert found(changed, longs_only) == without
    for regime in (Regime.TREND_UP, Regime.TREND_DOWN):
        assert found(change(regime=at_row(coin.regime, int(regime)))) == list(COINS[1:])
    blocked = change(longs_blocked=at_row(coin.longs_blocked, True))
    assert found(blocked) == without
    assert found(blocked, longs_only=False) == list(COINS[1:])
    assert found(change(tradable=at_row(coin.market.tradable, False))) == without
    for value in (np.nan, 0.0):
        volumes = at_row(coin.market.past_volume, value)
        assert found(change(past_volume=volumes)) == without
    missing = {**coin.returns, "return_30d": at_row(coin.returns["return_30d"], np.nan)}
    assert found(change(returns=missing)) == without
    assert found(change(returns=missing), v=H2A.variants[1]) == list(COINS[1:])
    btc = data.coins[BTC]
    no_btc = replace(
        btc, returns={**btc.returns, "return_30d": at_row(btc.returns["return_30d"], np.nan)}
    )
    assert found(Dataset(GRID, {**data.coins, BTC: no_btc})) == []


def test_decisions_use_only_that_rows_scores_and_the_months_list(data: Dataset) -> None:
    row = int(GRID.get_indexer([START + 63 * DAY])[0])
    for strategy in (H2A, H2B):
        for variant in strategy.variants:
            decision = decide(data, LISTS, strategy, variant, BTC, row)
            column = f"return_{variant.days}d"
            own = {n: data.coins[n].returns[column][row] for n in COINS[1 : variant.top]}
            order = sorted(own, key=own.get)  # type: ignore[arg-type]
            btc = data.coins[BTC].returns[column][row]
            better = [name for name in order if own[name] > btc]
            count = min(3, len(better))
            if strategy.long_short:
                count = min(count, len(order) - len(better))
                assert side(decision.weights, -1) == set(order[:count])
            assert side(decision.weights, 1) == set(order[len(order) - count :])


def test_rebalances_are_at_the_start_and_every_monday_at_midnight() -> None:
    start, end = (int(r) for r in GRID.get_indexer([FOLDS[0].test.start, FOLDS[0].test.end]))
    times = GRID[rebalance_rows(GRID, start, end)]
    assert times[0] == FOLDS[0].test.start
    for time in times[1:]:
        assert (time.day_name(), time.hour, time.minute) == ("Monday", 0, 0)
    assert list(np.diff(times[1:].to_numpy()) / np.timedelta64(1, "D")) == [7] * (len(times) - 2)
    assert len(times) == 1 + sum(
        (FOLDS[0].test.start + n * DAY).day_of_week == 0 for n in range(1, 40)
    )
    # Starting on a Monday doesn't rebalance twice, and the end isn't included.
    monday = int(GRID.get_indexer([pd.Timestamp("2024-01-08", tz="UTC")])[0])
    assert rebalance_rows(GRID, monday, monday + 7 * 96) == [monday]


# --- walk-forward -----------------------------------------------------------------------------------


@pytest.mark.parametrize("strategy", [H2A, H2B], ids=["H2a", "H2b"])
def test_training_never_uses_later_data(data: Dataset, strategy) -> None:  # noqa: ANN001
    train = FOLDS[0].train
    later = np.asarray(GRID > train.end)
    coins = {}
    for number, (name, coin) in enumerate(data.coins.items()):
        market = coin.market
        prices = {
            key: np.where(later, getattr(market, key) * (2 + number), getattr(market, key))
            for key in ("open", "high", "low", "close", "last_close")
        }
        returns = {key: np.where(later, 9.0, values) for key, values in coin.returns.items()}
        coins[name] = replace(
            coin,
            market=replace(market, **prices, tradable=market.tradable & ~later),
            regime=np.where(later, 0, coin.regime),
            returns=returns,
        )
    changed = Dataset(GRID, coins)
    for variant in strategy.variants:
        expected = train_score(data, LISTS, strategy, variant, BTC, train, COSTLY)
        assert expected.active_days > 0
        assert (
            train_score(changed, LISTS, strategy, variant, BTC, train, COSTLY) == expected
        )
        parts = expected.parts
        assert parts["net"] == pytest.approx(
            parts["gross"] - parts["slippage"] - parts["fees"] + parts["funding"]
        )


def test_choose_needs_60_days_and_a_sharpe_above_0() -> None:
    def scores(*values: tuple[int, float | None]) -> list[RotationScore]:
        rest = [(99, -1.0)] * (4 - len(values))
        return [
            RotationScore(v.name, days, sharpe, 0.0, {})
            for v, (days, sharpe) in zip(H2A.variants, [*values, *rest], strict=True)
        ]

    assert choose(H2A, scores((60, 0.5), (60, 0.5))) is H2A.variants[0]
    assert choose(H2A, scores((60, 0.5), (60, 0.6))) is H2A.variants[1]
    assert choose(H2A, scores((59, 5.0), (60, 0.1))) is H2A.variants[1]
    assert choose(H2A, scores((99, 0.0), (99, None))) is None
    with pytest.raises(ValueError, match="order"):
        choose(H2A, scores()[::-1])


def make_choices(*numbers: int | None, strategy=H2B) -> list[RotationChoice]:  # noqa: ANN001
    return [
        RotationChoice(fold, (), None if n is None else strategy.variants[n])
        for fold, n in zip(FOLDS, numbers, strict=True)
    ]


def test_folds_are_separate_runs_and_untraded_folds_stay_in_cash(data: Dataset) -> None:
    test = run_test(data, LISTS, H2B, make_choices(1, 2), BTC, COSTLY)
    first, second = test.results()
    assert second.equity[0] == first.equity[-1]
    assert len(test.equity) == 80 * 96 + 1
    assert test.equity.index[0] == FOLDS[0].test.start
    assert test.equity.index[-1] == FOLDS[1].test.end
    assert len(test.daily.net) == 80
    np.testing.assert_allclose(
        np.cumprod(1 + test.daily.returns)[-1], 1 + test.total_return, rtol=1e-12
    )
    np.testing.assert_allclose(sum(test.daily.coins.values()), test.daily.net, atol=1e-6)
    _, alone = run_period(
        data, LISTS, H2B, H2B.variants[1], BTC, FOLDS[0].test, COSTLY
    )
    np.testing.assert_array_equal(alone.equity, first.equity)

    skipped = run_test(data, LISTS, H2B, make_choices(None, 2), BTC, COSTLY)
    assert skipped.folds[0].result is None
    assert not skipped.daily.returns[:40].any()
    assert not skipped.daily.active[:40].any()
    assert skipped.daily.active[40:].any()
    assert (skipped.equity.iloc[: 40 * 96 + 1] == COSTLY.starting_equity).all()
    nothing = run_test(data, LISTS, H2B, make_choices(None, None), BTC, COSTLY)
    assert nothing.total_return == 0
    assert nothing.daily.coins == {}
    assert random_portfolios(data, H2B, nothing, COSTLY, runs=2) is None


def test_delayed_orders_use_the_same_decisions(data: Dataset) -> None:
    normal = run_test(data, LISTS, H2A, make_choices(0, 0, strategy=H2A), BTC, COSTLY)
    delayed = run_test(
        data, LISTS, H2A, make_choices(0, 0, strategy=H2A), BTC, COSTLY, delay_bars=1
    )
    for one, two in zip(normal.folds, delayed.folds, strict=True):
        assert one.decisions == two.decisions
    assert delayed.total_return != normal.total_return


def test_a_period_off_the_grid_is_refused(data: Dataset) -> None:
    outside = Period(START - DAY, START + DAY)
    with pytest.raises(ValueError, match="time grid"):
        run_period(data, LISTS, H2A, H2A.variants[0], BTC, outside, FREE)


# --- random portfolios ---------------------------------------------------------------------------------


def make_decision(row: int, longs: str, shorts: str, allowed: str) -> Decision:
    size = 1 / 6
    return Decision(
        row,
        tuple(Candidate(name, 0.1, rank) for rank, name in enumerate(allowed, start=1)),
        {**dict.fromkeys(longs, size), **dict.fromkeys(shorts, -size)},
    )


def side(weights: dict[str, float], direction: int) -> set[str]:
    return {name for name, weight in weights.items() if weight * direction > 0}


def test_random_portfolios_match_numbers_sizes_and_coins_kept() -> None:
    every = "ABCDEFGHIJKLMNO"
    decisions = [
        make_decision(0, "ABC", "DEF", every),
        make_decision(1, "ABG", "DHI", every),  # keeps 2 longs and 1 short
        make_decision(2, "AB", "DH", every),  # keeps 2 of each
        make_decision(3, "", "", every),
        make_decision(4, "AB", "DH", every),  # everything is new
    ]
    kept = {1: (2, 1), 2: (2, 2), 4: (0, 0)}
    different = set()
    for number in range(200):
        found, missing = random_weights(decisions, np.random.default_rng(number))
        assert missing == 0
        different.add(tuple(sorted(found[0].items())))
        for index, (decision, weights) in enumerate(zip(decisions, found, strict=True)):
            for direction in (1, -1):
                assert len(side(weights, direction)) == len(side(decision.weights, direction))
                if index in kept:
                    same = side(weights, direction) & side(found[index - 1], direction)
                    assert len(same) == kept[index][0 if direction > 0 else 1]
            assert all(abs(weight) == 1 / 6 for weight in weights.values())
    assert len(different) > 150
    first, _ = random_weights(decisions, np.random.default_rng(1))
    assert random_weights(decisions, np.random.default_rng(1))[0] == first


def test_random_coins_must_be_allowed_and_lost_ones_are_counted() -> None:
    decisions = [
        make_decision(0, "AB", "CD", "ABCDEFGH"),
        make_decision(1, "AB", "CD", "ABCD"),  # only these four are left
    ]
    total = 0
    for number in range(50):
        found, missing = random_weights(decisions, np.random.default_rng(number))
        assert set(found[1]) == set("ABCD")
        lost = sum(
            2 - len(side(found[0], direction) & set("ABCD")) for direction in (1, -1)
        )
        assert missing == lost
        total += missing
    assert total > 0
    # With only a few coins, old ones may have to be chosen again.
    forced = [make_decision(0, "AB", "", "ABC"), make_decision(1, "BC", "", "ABC")]
    for number in range(20):
        found, missing = random_weights(forced, np.random.default_rng(number))
        assert (len(found[1]), missing) == (2, 0)


def test_every_coin_is_equally_likely() -> None:
    decision = make_decision(0, "ABC", "DEF", "ABCDEFGHIJ")
    counts = dict.fromkeys("ABCDEFGHIJ", 0)
    for number in range(3000):
        found, _ = random_weights([decision], np.random.default_rng(number))
        for name in side(found[0], 1):
            counts[name] += 1
    assert all(780 < count < 1020 for count in counts.values())


@pytest.mark.parametrize("strategy", [H2A, H2B], ids=["H2a", "H2b"])
def test_random_results_are_repeatable_and_use_the_same_engine(
    data: Dataset, strategy, monkeypatch: pytest.MonkeyPatch  # noqa: ANN001
) -> None:
    test = run_test(data, LISTS, strategy, make_choices(1, None, strategy=strategy), BTC, COSTLY)
    first = random_portfolios(data, strategy, test, COSTLY, runs=6)
    assert first == random_portfolios(data, strategy, test, COSTLY, runs=6)
    assert first is not None
    more = random_portfolios(data, strategy, test, COSTLY, runs=8)
    assert more is not None and more.sharpe[:6] == first.sharpe
    assert len(set(first.sharpe)) == 6
    # Costs always make the result worse.
    assert all(a < b for a, b in zip(first.sharpe, first.before_costs, strict=True))
    # Using the real coins gives the strategy's own result.
    monkeypatch.setattr(
        rotation_study, "random_weights", lambda decisions, _: ([d.weights for d in decisions], 0)
    )
    same = random_portfolios(data, strategy, test, COSTLY, runs=1)
    assert same is not None
    own = rotation_study.sharpe(test.daily.returns)
    assert same.sharpe[0] == pytest.approx(own, rel=1e-9)
    assert same.before_costs[0] == pytest.approx(
        rotation_study.sharpe(test.daily.before_costs), rel=1e-9
    )


def test_a_made_up_edge_beats_random_coins() -> None:
    """Scores cheat on purpose, using the next week's return."""
    data = make_data(seed=3)
    coins = {}
    for name, coin in data.coins.items():
        close = pd.Series(coin.market.close)
        future = (close.shift(-7 * 96) / close - 1).to_numpy()
        coins[name] = replace(coin, returns={key: future for key in coin.returns})
    cheating = Dataset(GRID, coins)
    test = run_test(cheating, LISTS, H2B, make_choices(1, 1), BTC, COSTLY)
    result = random_portfolios(cheating, H2B, test, COSTLY, runs=200)
    assert result is not None
    assert result.p == result.p_before_costs == 1 / 201


# --- look-ahead -------------------------------------------------------------------------------------------

NAMES = ("BTCUSDT", "AUSDT", "BUSDT", "CUSDT", "DUSDT", "EUSDT", "FUSDT")
FIRST = pd.Timestamp("2026-04-15", tz="UTC")


@pytest.fixture(scope="module")
def market() -> Market:
    return make_market(days=135, coins=NAMES, seed=6)


def decisions_table(
    inputs: Market, cheat: bool = False
) -> dict[str, pd.DataFrame]:
    """All 8 variants' scores and weights at every 4h close."""
    months = pd.date_range("2026-01-01", "2026-06-01", freq="MS")
    lists = {month.date(): NAMES for month in months}
    found = build_dataset(
        inputs.candles,
        {name: inputs.coin(name).funding for name in NAMES},
        lists, [], start=FIRST, end=inputs.end, btc="BTCUSDT", block_alt_longs=True,
    )  # fmt: skip
    rows = [r for r, t in enumerate(found.times) if t.hour % 4 == 0 and t.minute == 0]
    tables = {}
    for strategy in ROTATIONS.values():
        for variant in strategy.variants:
            values = []
            for row in rows:
                at = min(row + 1, len(found.times) - 1) if cheat else row
                decision = decide(found, lists, strategy, variant, "BTCUSDT", at)
                scores = {c.symbol: c.score for c in decision.candidates}
                values.append(
                    [scores.get(n, np.nan) for n in NAMES]
                    + [decision.weights.get(n, 0.0) for n in NAMES]
                )
            columns = [f"score {n}" for n in NAMES] + [f"weight {n}" for n in NAMES]
            tables[f"{strategy.name} {variant.name}"] = pd.DataFrame(
                values, index=found.times[rows], columns=columns
            )
    return tables


def test_no_score_or_choice_uses_later_prices_including_btcs(market: Market) -> None:
    original = decisions_table(market)
    assert len(original) == 8
    for name, table in original.items():
        weights = table[[c for c in table if c.startswith("weight")]]
        assert (weights > 0).any().any(), name
        assert (weights < 0).any().any() == name.startswith("H2b"), name
    t = FIRST + pd.Timedelta(days=20)
    assert find_lookahead(decisions_table, market, [t - BAR, t, t + BAR]) == []


def test_scores_that_cheat_are_caught(market: Market) -> None:
    t = FIRST + pd.Timedelta(days=20)
    assert find_lookahead(lambda inputs: decisions_table(inputs, cheat=True), market, [t])


def test_later_btc_prices_alone_cannot_change_earlier_choices(market: Market) -> None:
    t = FIRST + pd.Timedelta(days=20)
    candles = dict(market.candles)
    frame = candles["BTCUSDT"].copy()
    later = frame.index + BAR > t
    frame.loc[later, ["open", "high", "low", "close"]] *= 3
    candles["BTCUSDT"] = frame
    changed = decisions_table(replace(market, candles=candles))
    differs = False
    for name, table in decisions_table(market).items():
        pd.testing.assert_frame_equal(
            changed[name][changed[name].index <= t], table[table.index <= t], check_exact=True
        )
        differs |= not changed[name].equals(table)
    assert differs  # the change does matter afterwards
