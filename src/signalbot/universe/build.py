"""Build, check and save the past watchlists, using only data from before the holdout."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Engine, text

from signalbot.config import PastWatchlistConfig, UniverseConfig
from signalbot.marketdata.scope import HOLDOUT_START
from signalbot.universe.past import (
    Contract,
    Overlap,
    PastWatchlist,
    contract_kind,
    months,
    next_month,
    past_watchlist,
    restarts,
)

FIRST_LIST = date(2023, 3, 1)
LAST_LIST = date(2026, 8, 1)  # the last one before the holdout
LAST_MONTH = f"{LAST_LIST:%Y-%m}"  # the last month of data that may be downloaded
# Covers the 600 4h bars (100 days) of warm-up before a coin's first list.
WARMUP_MONTHS = 4
BTC = "BTCUSDT"


class ListsNotFinal(RuntimeError):
    """A person still needs to decide something, so the lists can't be used."""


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

    @property
    def overlaps(self) -> list[tuple[date, Overlap]]:
        """Every month in which two symbols of the same coin both qualified."""
        return [(item.month, overlap) for item in self.lists for overlap in item.overlaps]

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
    """Actual USDT volume for each archive symbol, before the holdout only.

    It doesn't read any prices.
    """
    volumes: dict[str, dict[date, Decimal]] = {}
    query = text(
        "SELECT market_id, day, quote_volume FROM research.daily_candles "
        "WHERE day < :end ORDER BY market_id, day"
    )
    with engine.connect() as connection:
        for market_id, day, volume in connection.execute(query, {"end": HOLDOUT_START.date()}):
            volumes.setdefault(market_id, {})[day] = volume
    return volumes


def build_past_universe(
    engine: Engine, exchange: str, config: UniverseConfig, decisions: PastWatchlistConfig
) -> PastUniverse:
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
    kinds = {
        market_id: contract_kind(market_id, contracts, config, decisions.confirmed_crypto)
        for market_id in volumes
    }
    lists = tuple(
        past_watchlist(month, volumes, kinds, config, decisions.same_coin)
        for month in months(FIRST_LIST, LAST_LIST)
    )
    return PastUniverse(lists, contracts, listed_at, volumes)


def require_final(result: PastUniverse, decisions: PastWatchlistConfig) -> None:
    """Refuse lists with unclear contracts, or reused symbols without a start date."""
    if result.unclear:
        raise ListsNotFinal(f"needs a decision: {', '.join(result.unclear)}")
    starts = {item.market_id: item.day for item in decisions.valid_from}
    for market_id, days in result.reused().items():
        # Data may start only once the symbol was last reused.
        if market_id not in starts or starts[market_id] < max(days):
            raise ListsNotFinal(
                f"{market_id} may have been reused on {max(days)}, so it needs a start date"
            )


def save_watchlists(
    engine: Engine, result: PastUniverse, decisions: PastWatchlistConfig
) -> int:
    """Replace every saved list with the final ones, in one transaction."""
    require_final(result, decisions)
    rows = [
        {
            "month": item.month,
            "market_id": member.market_id,
            "rank": member.rank,
            "volume": member.median_daily_volume,
        }
        for item in result.lists
        for member in item.members
    ]
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM research.past_watchlists"))
        connection.execute(
            text(
                "INSERT INTO research.past_watchlists "
                "(month, market_id, rank, median_daily_volume) "
                "VALUES (:month, :market_id, :rank, :volume)"
            ),
            rows,
        )
    return len(rows)


def needed_months(listed: Sequence[date]) -> tuple[str, str]:
    """The first and last months of data for a coin, including warm-up.

    One extra month lets trades opened at the end of the last one finish. It
    never goes past the last month before the holdout.
    """
    first = min(listed)
    number = first.year * 12 + first.month - 1 - WARMUP_MONTHS
    start = date(number // 12, number % 12 + 1, 1)
    return f"{start:%Y-%m}", min(f"{next_month(max(listed)):%Y-%m}", LAST_MONTH)


def wanted_months(listed: Mapping[str, Sequence[date]]) -> dict[str, tuple[str, str]]:
    """The months to download for each coin. BTC needs them all, for regimes."""
    everything = dict(listed) | {BTC: months(FIRST_LIST, LAST_LIST)}
    return {market_id: needed_months(found) for market_id, found in sorted(everything.items())}
