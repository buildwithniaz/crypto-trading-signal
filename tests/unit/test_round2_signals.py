"""Every H1 and H3 rule, for longs and shorts, plus look-ahead tests for all 12 variants."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from lookahead import BAR, START, Market, find_lookahead, make_market
from test_signals_lookahead import setup_input as real_input

from signalbot.features.indicators import channel
from signalbot.regime.classifier import Regime
from signalbot.setups.base import (
    CONTEXT,
    LONG,
    SHORT,
    SetupInput,
    Strategy,
    Variant,
    find_signals,
    planned_stop_is_valid,
)
from signalbot.setups.library import STRATEGIES
from signalbot.setups.slow import H1, H3, SLOW_STRATEGIES, SlowVariant, slow_columns

FOUR = pd.Timedelta(hours=4)
BOTH = pytest.mark.parametrize("direction", [LONG, SHORT])
Bar = tuple[float, float, float]  # high, low, close


def make_input(
    bars: list[Bar | None],
    direction: int,
    *,
    crowd: list[float] | None = None,
    rate: float = 0.001,
    regime: list[Regime] | Regime = Regime.RANGE,
    blocked: bool = False,
    atr: float = 1.0,
    extra: dict[int, dict[str, float]] | None = None,
) -> SetupInput:
    """4h bars for a long. For shorts, every price p becomes 200 - p.

    `crowd` is how extreme funding is at each 4h close, against the direction
    that the trade takes. NaN means it's unavailable.
    """
    index = pd.date_range(START + FOUR, periods=len(bars), freq=FOUR)
    rows = [(np.nan,) * 3 if bar is None else bar for bar in bars]
    four = pd.DataFrame(rows, columns=["high", "low", "close"], index=index, dtype=float)
    if direction == SHORT:
        four = pd.DataFrame(
            {"high": 200 - four["low"], "low": 200 - four["high"], "close": 200 - four["close"]}
        )
    four["open"] = four["close"]
    four["atr14"] = atr
    for length in (3, 60, 120):
        four = four.join(channel(four, length).add_prefix("channel_").add_suffix(f"_{length}"))
    times = pd.date_range(START + BAR, index[-1], freq=BAR)
    table = pd.DataFrame({"close": four["close"].reindex(times)}, index=times)
    for name in CONTEXT:
        table[name] = 0.0
    if crowd is not None:
        share = pd.Series(crowd, index=index).reindex(times, method="bfill")
        against = "funding_below" if direction == LONG else "funding_above"
        table[against] = share
        table["funding_8h"] = (-direction * rate) + 0 * share
    values = regime if isinstance(regime, list) else [regime] * len(bars)
    regimes = pd.DataFrame(
        {
            "regime": pd.Series([int(v) for v in values], index=index).reindex(
                times, method="bfill"
            ),
            "btc_regime": int(Regime.RANGE),
            "longs_blocked": blocked,
        },
        index=times,
    )
    for bar, changes in (extra or {}).items():
        for name, value in changes.items():
            table.loc[index[bar], name] = value
    return SetupInput({"15m": table, "4h": four}, regimes)


def found_bars(strategy: Strategy, data: SetupInput, rule: str) -> list[int]:
    variant = next(v for v in strategy.variants if v.rule == rule)
    times = find_signals(strategy, variant, data).index
    assert set(times) <= set(data.tables["4h"].index)  # only when a 4h bar closes
    return [data.tables["4h"].index.get_loc(t) for t in times]


# --- variants ------------------------------------------------------------------------------


def test_variants_match_the_pre_registered_list_and_order() -> None:
    assert [v.name for v in H1.variants] == [
        "5%-24h-top10", "5%-24h-top20", "5%-72h-top10", "5%-72h-top20",
        "10%-24h-top10", "10%-24h-top20", "10%-72h-top10", "10%-72h-top20",
    ]  # fmt: skip
    assert [v.name for v in H3.variants] == [
        "60bar-3atr-top10", "60bar-5atr-top10", "120bar-3atr-top10", "120bar-5atr-top10",
    ]  # fmt: skip
    for strategy in (H1, H3):
        for variant in strategy.variants:
            assert isinstance(variant, SlowVariant)
            assert variant.target_r == np.inf
            assert variant.hold <= strategy.time_stop
    assert slow_columns(H1.variants[2]) == {"stop_atr": 3, "hold_bars": 288, "trail_atr": 0}
    assert slow_columns(H3.variants[1]) == {"stop_atr": 5, "hold_bars": 1920, "trail_atr": 5}


def test_round_1_and_the_scanner_do_not_use_these_strategies() -> None:
    assert not set(SLOW_STRATEGIES) & set(STRATEGIES)


# --- H1 ---------------------------------------------------------------------------------------

FLAT: Bar = (101.0, 99.0, 100.0)
EXTREME, NORMAL = 0.95, 0.5


def h1(bars: list[Bar | None], crowd: list[float], direction: int = LONG, **options) -> list[int]:  # noqa: ANN003
    return found_bars(H1, make_input(bars, direction, crowd=crowd, **options), "5%")


@BOTH
def test_signal_after_three_bars_without_a_new_extreme(direction: int) -> None:
    # Extreme funding starts at bar 7, so bars 8, 9 and 10 make the count reach 3.
    crowd = [NORMAL] * 7 + [EXTREME] * 8
    data = make_input([FLAT] * 15, direction, crowd=crowd)
    assert found_bars(H1, data, "5%") == [10]  # only one signal per episode
    signal = find_signals(H1, H1.variants[0], data).iloc[0]
    assert signal["direction"] == direction
    assert signal["stop"] == 100 - 3 * direction


@BOTH
def test_a_new_extreme_moves_the_level_and_restarts_the_count(direction: int) -> None:
    crowd = [NORMAL] * 7 + [EXTREME] * 10
    bars: list[Bar | None] = [FLAT] * 17
    bars[9] = (101, 98.9, 100)
    bars[11] = (101, 98.9, 100)  # equal to the new level, so it isn't a new extreme
    assert h1(bars, crowd, direction) == [12]
    bars[11] = (101, 98.8, 100)
    assert h1(bars, crowd, direction) == [14]


@BOTH
def test_the_level_covers_exactly_six_bars_including_the_first(direction: int) -> None:
    crowd = [NORMAL] * 7 + [EXTREME] * 6
    bars: list[Bar | None] = [FLAT] * 13
    bars[9] = (101, 97.5, 100)
    bars[2] = (101, 97.0, 100)  # the first of the six bars ending at bar 7
    assert h1(bars, crowd, direction) == [10]
    bars[2], bars[1] = FLAT, (101, 97.0, 100)  # too old, so bar 9 is a new extreme
    assert h1(bars, crowd, direction) == [12]


@BOTH
def test_funding_must_be_extreme_and_paid_by_the_crowd(direction: int) -> None:
    bars: list[Bar | None] = [FLAT] * 12
    steady = [NORMAL] * 7 + [0.95] * 5
    assert h1(bars, steady, direction) == [10]
    assert h1(bars, [NORMAL] * 7 + [0.9499] * 5, direction) == []
    assert h1(bars, steady, direction, rate=0.0) == []
    assert h1(bars, steady, direction, rate=-0.001) == []
    ten = make_input(bars, direction, crowd=[NORMAL] * 7 + [0.90] * 5)
    assert found_bars(H1, ten, "10%") == [10]
    assert found_bars(H1, ten, "5%") == []


@BOTH
@pytest.mark.parametrize("gap", [NORMAL, np.nan])
def test_the_episode_ends_when_funding_is_not_extreme_or_not_known(
    direction: int, gap: float
) -> None:
    crowd = [NORMAL] * 7 + [EXTREME] * 3 + [gap] + [EXTREME] * 6
    assert h1([FLAT] * 17, crowd, direction) == [14]
    # A second episode can give another signal.
    crowd = [NORMAL] * 7 + [EXTREME] * 4 + [gap] + [EXTREME] * 5
    assert h1([FLAT] * 17, crowd, direction) == [10, 15]


@BOTH
def test_a_missing_bar_ends_the_episode_and_six_new_bars_are_needed(direction: int) -> None:
    bars: list[Bar | None] = [FLAT] * 20
    bars[9] = None
    crowd = [NORMAL] * 7 + [EXTREME] * 13
    # Bars 10 to 15 give the first complete level, so the count reaches 3 at bar 18.
    assert h1(bars, crowd, direction) == [18]
    # There aren't six bars yet at the start of the data.
    assert h1([FLAT] * 10, [EXTREME] * 10, direction) == [8]


@BOTH
def test_a_blocked_signal_waits_but_a_used_one_does_not_repeat(direction: int) -> None:
    crowd = [NORMAL] * 7 + [EXTREME] * 8
    regimes = [Regime.RANGE] * 15
    regimes[10] = Regime.CHAOS
    regimes[11] = Regime.UNKNOWN
    assert h1([FLAT] * 15, crowd, direction, regime=regimes) == [12]
    for regime in (Regime.TREND_UP, Regime.TREND_DOWN):
        assert h1([FLAT] * 15, crowd, direction, regime=regime) == [10]
    blocked = h1([FLAT] * 15, crowd, direction, blocked=True)
    assert blocked == ([] if direction == LONG else [10])
    assert h1([FLAT] * 15, crowd, direction, atr=np.nan) == []


# --- H3 ---------------------------------------------------------------------------------------


def h3(bars: list[Bar | None], direction: int, rule: str = "60-3", **options) -> list[int]:  # noqa: ANN003
    return found_bars(H3, make_input(bars, direction, **options), rule)


@BOTH
def test_only_the_first_close_above_the_previous_channel_is_a_signal(direction: int) -> None:
    bars: list[Bar | None] = [FLAT] * 70
    bars[65] = (103, 99, 101.0)  # equal to the channel
    assert h3(bars, direction) == []
    bars[65] = (103, 99, 101.1)
    bars[66] = (104, 100, 103.5)  # still above its own channel, so it isn't new
    bars[68] = (105, 100, 104.5)  # bar 67 closed back inside, so this is new
    assert h3(bars, direction) == [65, 68]
    data = make_input(bars, direction)
    for variant, distance in ((H3.variants[0], 3), (H3.variants[1], 5)):
        signal = find_signals(H3, variant, data).iloc[0]
        close = 101.1 if direction == LONG else 200 - 101.1
        assert signal["stop"] == pytest.approx(close - direction * distance)


@BOTH
def test_the_channel_needs_every_bar_for_this_close_and_the_one_before(direction: int) -> None:
    for length, rule in ((60, "60-3"), (120, "120-5")):
        bars: list[Bar | None] = [FLAT] * (length + 2)
        # The close before it needs a complete channel too.
        bars[length] = (103, 99, 102)
        assert h3(bars, direction, rule) == []
        bars[length] = FLAT
        bars[length + 1] = (103, 99, 102)
        assert h3(bars, direction, rule) == [length + 1]
        for missing in (0, 1, length):
            changed = list(bars)
            changed[missing] = None
            assert h3(changed, direction, rule) == []


@BOTH
def test_h3_uses_the_regime_rules(direction: int) -> None:
    bars: list[Bar | None] = [FLAT] * 65
    bars[62] = (103, 99, 102)
    for regime in Regime:
        allowed = regime not in (Regime.UNKNOWN, Regime.CHAOS)
        assert h3(bars, direction, regime=regime) == ([62] if allowed else [])
    assert h3(bars, direction, blocked=True) == ([] if direction == LONG else [62])
    assert h3(bars, direction, atr=0.0) == []


@BOTH
def test_planned_stop_limits(direction: int) -> None:
    for distance, valid in (
        (2.5, True), (3.5, True), (3.0, True), (2.49, False), (3.51, False), (-3, False),
    ):  # fmt: skip
        assert planned_stop_is_valid(100, 100 - direction * distance, 1, 3, direction) is valid
    for price, atr in ((np.nan, 1), (100, np.nan), (100, 0)):
        assert planned_stop_is_valid(price, 97, atr, 3) is False
    # Even a plan smaller than the tolerance can't have its stop on the wrong side.
    assert planned_stop_is_valid(100, 100, 1, 0.4) is False


# --- look-ahead ----------------------------------------------------------------------------------

CASES = [(s, v) for s in SLOW_STRATEGIES.values() for v in s.variants]


@pytest.fixture(scope="module")
def market() -> Market:
    """Funding that stays high or low for a while, as real funding does."""
    coins = ("A/USDT:USDT", "BTC/USDT:USDT")
    found = make_market(days=230, coins=coins, seed=4)
    random = np.random.default_rng(9)
    funding = {}
    for name, rates in found.funding.items():
        noise = random.normal(0, 0.0001, len(rates))
        values = np.zeros(len(rates))
        for number in range(1, len(rates)):
            values[number] = 0.97 * values[number - 1] + noise[number]
        funding[name] = pd.Series(values, index=rates.index)
    return replace(found, funding=funding)


@pytest.fixture(scope="module")
def original(market: Market) -> SetupInput:
    return real_input(market)


def test_every_rule_gives_both_directions(original: SetupInput) -> None:
    """Otherwise, the look-ahead tests could miss half of a rule."""
    for strategy in SLOW_STRATEGIES.values():
        found = pd.concat([find_signals(strategy, v, original) for v in strategy.variants])
        assert set(found["direction"]) == {LONG, SHORT}, strategy.name


@pytest.mark.parametrize(
    ("strategy", "variant"), CASES, ids=[f"{s.name} {v.name}" for s, v in CASES]
)
def test_no_signal_uses_later_data(
    strategy: Strategy, variant: Variant, market: Market, original: SetupInput
) -> None:
    signals = find_signals(strategy, variant, original)
    assert len(signals) >= 3, "too few signals for a useful test"
    middle = signals.index[len(signals) // 2]

    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        return {"signals": find_signals(strategy, variant, real_input(inputs))}

    assert find_lookahead(compute, market, [middle - BAR, middle, middle + BAR]) == []


@pytest.mark.parametrize("strategy", list(SLOW_STRATEGIES.values()), ids=list(SLOW_STRATEGIES))
def test_a_cheating_version_of_each_strategy_is_caught(
    strategy: Strategy, market: Market, original: SetupInput
) -> None:
    def cheat(side, rule):  # noqa: ANN001, ANN202
        close = side.price("15m", "close")
        found = strategy.find(side, rule)
        return [f for f in found if f[0] + 96 < len(close) and close[f[0] + 96] > close[f[0]]]

    cheating = replace(strategy, find=cheat)
    variant = strategy.variants[-1]
    cutoffs = list(find_signals(cheating, variant, original).index[:3])

    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        return {"signals": find_signals(cheating, variant, real_input(inputs))}

    assert find_lookahead(compute, market, cutoffs)
