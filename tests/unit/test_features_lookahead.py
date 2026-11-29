"""No registered feature may use data from after its time."""

import ast

import pandas as pd
import pytest
from lookahead import Market, boundary_cutoffs, find_lookahead, make_market

from signalbot.config import PROJECT_ROOT
from signalbot.features.library import FEATURES, Feature, compute_features
from signalbot.features.timeframes import latest_known

FEATURES_DIR = PROJECT_ROOT / "src" / "signalbot" / "features"


@pytest.fixture(scope="module")
def market() -> Market:
    # Over 90 days, so the funding ranks are tested too.
    return make_market(days=100)


def test_every_feature_gives_values_to_test(market: Market) -> None:
    """A feature that's always empty would pass the look-ahead test for nothing."""
    result = compute_features(market.coin("A"))
    for timeframe, table in result.items():
        before_cutoffs = table[table.index <= boundary_cutoffs(market, 96)[0]]
        needs_more = {"ema200"} if timeframe == "4h" and len(before_cutoffs) < 200 else set()
        empty = [c for c in table if before_cutoffs[c].notna().sum() == 0 and c not in needs_more]
        assert empty == [], timeframe


@pytest.mark.parametrize("name", sorted(FEATURES))
def test_no_feature_uses_later_data(name: str, market: Market) -> None:
    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        return compute_features(inputs.coin("A"), {name: FEATURES[name]})

    assert find_lookahead(compute, market, boundary_cutoffs(market, 96)) == []


def test_joined_timeframes_do_not_use_later_data() -> None:
    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        tables = compute_features(inputs.coin("A"))
        times = tables["15m"].index
        return {step: latest_known(tables[step], times, step) for step in ("30m", "1h", "4h")}

    market = make_market(days=40)
    assert find_lookahead(compute, market, boundary_cutoffs(market, 37)) == []


def _next_close(context) -> pd.DataFrame:
    return pd.DataFrame({"x": context.current["close"].shift(-1)})


def _centered_average(context) -> pd.DataFrame:
    return pd.DataFrame({"x": context.current["close"].rolling(5, center=True).mean()})


def _whole_history_average(context) -> pd.DataFrame:
    close = context.current["close"]
    return pd.DataFrame({"x": close - close.mean()})


def _back_filled(context) -> pd.DataFrame:
    close = context.current["close"]
    return pd.DataFrame({"x": close.where(close > close.shift(1)).bfill()})


def _unfinished_4h_bar(context) -> pd.DataFrame:
    close = context.current["close"]
    return pd.DataFrame({"x": close.groupby(close.index.ceil("4h")).transform("last")})


def _swing_on_its_own_bar(context) -> pd.DataFrame:
    low = context.current["low"]
    return pd.DataFrame({"x": low.where((low < low.shift(1)) & (low < low.shift(-1))).ffill()})


def _funding_without_lag(context) -> pd.DataFrame:
    rates = context.data.funding.rates
    rows = rates.index.searchsorted(context.current.index, side="right") - 1
    return pd.DataFrame({"x": rates.to_numpy()[rows]}, index=context.current.index)


@pytest.mark.parametrize(
    "cheat",
    [
        _next_close,
        _centered_average,
        _whole_history_average,
        _back_filled,
        _unfinished_4h_bar,
        _swing_on_its_own_bar,
        _funding_without_lag,
    ],
)
def test_every_kind_of_cheating_feature_is_caught(cheat) -> None:
    def compute(inputs: Market) -> dict[str, pd.DataFrame]:
        return compute_features(inputs.coin("A"), {"cheat": Feature("cheat", ("15m",), cheat)})

    market = make_market(days=12)
    assert find_lookahead(compute, market, boundary_cutoffs(market, 10))


def test_every_calculation_is_used_by_a_registered_feature() -> None:
    """Otherwise, an untested calculation could be used directly."""
    tree = ast.parse((FEATURES_DIR / "library.py").read_text(encoding="utf-8"))
    used = {
        node.id
        for function in tree.body
        if isinstance(function, ast.FunctionDef) and function.decorator_list
        for node in ast.walk(function)
        if isinstance(node, ast.Name)
    }
    calculations = {
        node.name
        for path in FEATURES_DIR.glob("*.py")
        if path.stem not in ("__init__", "library", "timeframes")
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
    }
    assert calculations
    assert calculations - used == set()
