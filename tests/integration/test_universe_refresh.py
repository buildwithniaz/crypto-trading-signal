from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import ccxt
import pytest

from signalbot.config import load_config
from signalbot.db.repository import Repository
from signalbot.exchange.client import Market
from signalbot.universe.selector import UniverseError, refresh_universe

NOW = datetime(2026, 11, 29, 0, 15, tzinfo=UTC)
CONFIG = load_config().universe.model_copy(update={"size": 1, "always_include": ["TAO"]})
BTC = Market(
    "BTC/USDT:USDT", "BTCUSDT", "BTC", "USDT", "USDT", "PERPETUAL", "COIN",
    Decimal(1), NOW - timedelta(days=900), True, True,
)
TAO = replace(BTC, symbol="TAO/USDT:USDT", market_id="TAOUSDT", base="TAO")


class FakeExchange:
    id = "binanceusdm"
    source = "binanceusdm:rest"

    def __init__(self, markets: list[Market], failing: str | None = None) -> None:
        self._markets = markets
        self._failing = failing
        self.ranges: set[tuple[datetime, datetime]] = set()

    async def server_time(self) -> datetime:
        return NOW

    async def markets(self) -> list[Market]:
        return self._markets

    async def daily_quote_volumes(self, market: Market, start: datetime, end: datetime):
        if market.symbol == self._failing:
            raise ccxt.NetworkError("down")
        self.ranges.add((start, end))
        volume = Decimal(100 if market.base == "BTC" else 10)
        return {start + timedelta(days=i): volume for i in range((end - start).days + 1)}


async def test_refresh_uses_30_completed_days_and_saves_the_result(repo: Repository) -> None:
    exchange = FakeExchange([BTC, TAO])
    await refresh_universe(exchange, repo, CONFIG, 2)
    # 29 Nov has only just begun, so the last completed day is 28 Nov.
    assert exchange.ranges == {
        (datetime(2026, 10, 30, tzinfo=UTC), datetime(2026, 11, 28, tzinfo=UTC))
    }
    assert repo.latest_snapshot("binanceusdm") == (NOW, [BTC.symbol, TAO.symbol])
    assert repo.listed_at("binanceusdm", BTC.symbol) == BTC.listed_at


async def test_failed_refresh_keeps_the_previous_watchlist(repo: Repository) -> None:
    await refresh_universe(FakeExchange([BTC, TAO]), repo, CONFIG, 2)
    with pytest.raises(UniverseError, match="TAO"):
        await refresh_universe(FakeExchange([BTC, TAO], TAO.symbol), repo, CONFIG, 2)
    assert repo.latest_snapshot("binanceusdm") == (NOW, [BTC.symbol, TAO.symbol])


async def test_delisted_contract_becomes_inactive(repo: Repository) -> None:
    await refresh_universe(FakeExchange([BTC, TAO]), repo, CONFIG, 2)
    await refresh_universe(FakeExchange([BTC]), repo, CONFIG, 2)
    assert repo.active_symbols("binanceusdm") == {BTC.symbol}
    assert repo.all_members("binanceusdm") == [BTC.symbol, TAO.symbol]
