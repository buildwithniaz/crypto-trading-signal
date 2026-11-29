from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from signalbot.config import UniverseConfig, load_config
from signalbot.exchange.client import Market
from signalbot.universe.selector import UniverseError, select

NOW = datetime(2026, 11, 29, 0, 15, tzinfo=UTC)


@pytest.fixture
def config() -> UniverseConfig:
    return load_config().universe.model_copy(
        update={"size": 2, "volume_lookback_days": 5, "always_include": ["TAO", "SOL"]}
    )


def market(base: str, age_days: int = 500, **changes) -> Market:
    result = Market(
        symbol=f"{base}/USDT:USDT",
        market_id=f"{base}USDT",
        base=base,
        quote="USDT",
        settle="USDT",
        contract_type="PERPETUAL",
        underlying_type="COIN",
        contract_size=Decimal(1),
        listed_at=NOW - timedelta(days=age_days),
        active=True,
        is_crypto=True,
    )
    return replace(result, **changes)


def run(config: UniverseConfig, *entries: tuple[Market, list[int]]):
    markets = [entry[0] for entry in entries]
    volumes = {m.symbol: [Decimal(v) for v in values] for m, values in entries}
    selection = select(markets, volumes, config, NOW)
    return {m.symbol.split("/")[0]: m for m in selection.members}, selection.missing


BTC = (market("BTC"), [100] * 5)
ETH = (market("ETH"), [90] * 5)
SOL = (market("SOL"), [80] * 5)
TAO = (market("TAO"), [10] * 5)


def test_ranked_and_always_included_are_merged_without_duplicates(config) -> None:
    members, missing = run(config, (SOL[0], [95] * 5), BTC, ETH, TAO)
    assert {base: (m.rank, m.reason) for base, m in members.items()} == {
        "BTC": (1, "ranked"),
        "SOL": (2, "ranked+always_include"),
        "TAO": (None, "always_include"),
    }
    assert members["TAO"].median_daily_volume == 10
    assert missing == []


def test_one_day_volume_spike_does_not_win(config) -> None:
    members, _ = run(config, BTC, ETH, SOL, TAO, (market("SPIKE"), [1, 1, 1, 1, 1_000_000]))
    assert "SPIKE" not in members


@pytest.mark.parametrize(
    "excluded",
    [
        market("NVDA", is_crypto=False),
        market("XAG"),
        market("SILVER"),
        market("USDC"),
        market("PAXG"),
        market("OLD", active=False),
        market("NEW", age_days=89),
        market("UNKNOWN", listed_at=None),
    ],
    ids=lambda m: m.base,
)
def test_ineligible_coins_are_never_ranked(config, excluded: Market) -> None:
    members, _ = run(config, BTC, ETH, SOL, TAO, (excluded, [10_000] * 5))
    assert excluded.base not in members


def test_exactly_90_days_old_is_allowed(config) -> None:
    members, _ = run(config, BTC, ETH, SOL, TAO, (market("AGED", age_days=90), [10_000] * 5))
    assert members["AGED"].rank == 1


def test_incomplete_volume_history_is_not_ranked(config) -> None:
    members, _ = run(config, BTC, ETH, SOL, TAO, (market("GAPPY"), [10_000] * 4))
    assert "GAPPY" not in members


def test_always_included_coin_skips_the_age_rule_only(config) -> None:
    members, missing = run(config, BTC, ETH, SOL, (market("TAO", age_days=5), []))
    assert members["TAO"].rank is None
    assert members["TAO"].median_daily_volume is None
    assert missing == []


@pytest.mark.parametrize("change", [{"active": False}, {"is_crypto": False}])
def test_unavailable_always_included_coin_is_reported_not_replaced(config, change) -> None:
    members, missing = run(config, BTC, ETH, SOL, (market("TAO", **change), [10] * 5))
    assert missing == ["TAO"]
    assert set(members) == {"BTC", "ETH", "SOL"}


def test_ties_always_give_the_same_order(config) -> None:
    first, _ = run(config, ETH, (BTC[0], [90] * 5), SOL, TAO)
    second, _ = run(config, (BTC[0], [90] * 5), ETH, SOL, TAO)
    assert first["BTC"].rank == second["BTC"].rank == 1


def test_too_few_coins_is_an_error(config) -> None:
    with pytest.raises(UniverseError, match="only 1"):
        run(config, BTC)
