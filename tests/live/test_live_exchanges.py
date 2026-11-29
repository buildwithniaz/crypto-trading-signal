"""Opt-in checks against the real public APIs: uv run pytest -m live"""

from datetime import UTC, datetime, timedelta

import pytest

from signalbot.config import load_config
from signalbot.exchange.capabilities import CAPABILITIES
from signalbot.exchange.client import PublicExchange
from signalbot.timeutils import TIMEFRAMES, floor_time

pytestmark = pytest.mark.live
SYMBOL = "BTC/USDT:USDT"
HOUR = timedelta(hours=1)


@pytest.mark.parametrize("exchange_id", sorted(CAPABILITIES))
async def test_public_data(exchange_id: str) -> None:
    async with PublicExchange(exchange_id, load_config().retry) as exchange:
        now = await exchange.server_time()
        assert abs(now - datetime.now(UTC)) < timedelta(minutes=1)

        markets = {market.symbol: market for market in await exchange.markets()}
        assert markets[SYMBOL].is_crypto and markets[SYMBOL].listed_at
        assert not markets["XAG/USDT:USDT"].is_crypto

        # Full pages, both recent and almost two years old.
        page = exchange.capabilities.candle_page
        for timeframe in ("15m", "30m", "1h"):
            step = TIMEFRAMES[timeframe]
            for start in (
                floor_time(now - timedelta(days=700), step),
                floor_time(now, step) - (page + 5) * step,
            ):
                candles = await exchange.candles(SYMBOL, timeframe, start, start + (page - 1) * step)
                assert [c.timestamp for c in candles] == [start + i * step for i in range(page)]

        funding = await exchange.funding(SYMBOL, now - timedelta(days=20), now)
        assert len(funding) >= 55

        end = floor_time(now, HOUR) - 3 * HOUR
        for timeframe in sorted(exchange.capabilities.oi_timeframes):
            step = TIMEFRAMES[timeframe]
            readings = await exchange.open_interest(SYMBOL, timeframe, end - 9 * step, end)
            assert [r.timestamp for r in readings] == [end - i * step for i in range(9, -1, -1)]
            assert 1_000 < readings[-1].amount < 1_000_000  # BTC, not contracts

        today = floor_time(now, TIMEFRAMES["1d"])
        start = today - timedelta(days=30)
        volumes = await exchange.daily_quote_volumes(
            markets[SYMBOL], start, today - timedelta(days=1)
        )
        assert sorted(volumes) == [start + timedelta(days=i) for i in range(30)]
        assert min(volumes.values()) > 10_000_000  # USDT, not BTC
