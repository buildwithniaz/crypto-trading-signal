"""Build every past watchlist and estimate the 15m download, without starting it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Engine, text

from signalbot.collector.kline_archive import ArchiveFile, KlineArchive
from signalbot.concurrency import run_limited
from signalbot.config import UniverseConfig
from signalbot.universe.past import (
    Contract,
    Kind,
    PastWatchlist,
    contract_kind,
    months,
    next_month,
    past_watchlist,
    restarts,
)

# The holdout's lists use only volume, never prices or returns. They're needed to
# know which coins its 15m data must cover.
FIRST_LIST = date(2023, 3, 1)
LAST_LIST = date(2026, 11, 1)
# Covers the 600 4h bars (100 days) of warm-up before a coin's first list.
WARMUP_MONTHS = 4
BTC = "BTCUSDT"


@dataclass(frozen=True)
class PastUniverse:
    lists: tuple[PastWatchlist, ...]
    contracts: Mapping[str, Contract]
    listed_at: Mapping[str, datetime | None]
    volumes: Mapping[str, Mapping[date, Decimal]]

    @property
    def listed(self) -> dict[str, list[date]]:
        """Each listed coin, with the months it's on the list."""
        return _months(self.lists, "members")

    @property
    def unclear(self) -> dict[str, list[date]]:
        """Each contract that needs a person to decide, with the months it affects."""
        return _months(self.lists, "unclear")

    def reused(self) -> dict[str, list[date]]:
        """Listed or unclear symbols that might have been used for more than one coin.

        Either trading restarted after a long break, or today's record says the
        contract was listed after its first archived trade.
        """
        found: dict[str, list[date]] = {}
        for market_id in {*self.listed, *self.unclear}:
            history = self.volumes[market_id]
            days = list(restarts(history))
            traded = [day for day, volume in history.items() if volume > 0]
            listed_at = self.listed_at.get(market_id)
            if listed_at and traded and listed_at.date() > min(traded):
                days.append(listed_at.date())
            if days:
                found[market_id] = sorted(set(days))
        return dict(sorted(found.items()))


def _months(lists: Sequence[PastWatchlist], group: str) -> dict[str, list[date]]:
    found: dict[str, list[date]] = {}
    for item in lists:
        for member in getattr(item, group):
            found.setdefault(member.market_id, []).append(item.month)
    return dict(sorted(found.items()))


def load_daily_volumes(engine: Engine) -> dict[str, dict[date, Decimal]]:
    """Actual USDT volume for each archive symbol. It doesn't read any prices."""
    volumes: dict[str, dict[date, Decimal]] = {}
    query = text(
        "SELECT market_id, day, quote_volume FROM research.daily_candles ORDER BY market_id, day"
    )
    with engine.connect() as connection:
        for market_id, day, volume in connection.execute(query):
            volumes.setdefault(market_id, {})[day] = volume
    return volumes


def build_past_universe(engine: Engine, exchange: str, config: UniverseConfig) -> PastUniverse:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT market_id, base, contract_type, underlying_type, listed_at "
                "FROM public.instruments WHERE exchange = :exchange"
            ),
            {"exchange": exchange},
        ).all()
    contracts = {row.market_id: Contract(*row[:4]) for row in rows}
    listed_at = {row.market_id: row.listed_at for row in rows}
    volumes = load_daily_volumes(engine)
    kinds = {market_id: contract_kind(market_id, contracts, config) for market_id in volumes}
    lists = tuple(
        past_watchlist(month, volumes, kinds, config) for month in months(FIRST_LIST, LAST_LIST)
    )
    return PastUniverse(lists, contracts, listed_at, volumes)


def needed_months(listed: Sequence[date]) -> tuple[str, str]:
    """The first and last 15m months for a coin, including warm-up.

    One extra month lets trades opened at the end of the last one finish.
    """
    first = min(listed)
    number = first.year * 12 + first.month - 1 - WARMUP_MONTHS
    start = date(number // 12, number % 12 + 1, 1)
    return f"{start:%Y-%m}", f"{next_month(max(listed)):%Y-%m}"


async def list_15m_files(
    archive: KlineArchive, listed: Mapping[str, Sequence[date]], concurrency: int
) -> dict[str, list[ArchiveFile]]:
    """The 15m files to download. This only lists them. BTC is always needed, for regimes."""
    everything = months(FIRST_LIST, LAST_LIST)
    wanted = dict(listed) | {BTC: everything}

    async def find(market_id: str) -> list[ArchiveFile]:
        return await archive.files(market_id, "15m", *needed_months(wanted[market_id]))

    found: dict[str, list[ArchiveFile]] = {}
    for market_id, result in await run_limited(sorted(wanted), concurrency, find):
        if isinstance(result, Exception):
            raise RuntimeError(f"can't list files for {market_id}: {result}") from result
        found[market_id] = result
    return found
