"""Rebuild the watchlist for the first day of each past month.

A month's list uses only days before it starts. It doesn't use today's active
status or the always-included coins, because those would be hindsight.

Contract types come from today's records. They only show whether a contract is
crypto, which shouldn't change. If a type isn't known, a person must decide.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from statistics import median

from signalbot.config import UniverseConfig

DAY = timedelta(days=1)
# A longer break means a new listing, so its age starts again. The symbol could
# have been reused for a different coin.
MAX_PAUSE = timedelta(days=7)

# Actual USDT volume for each day. Days without a candle are left out.
Volumes = Mapping[date, Decimal]


class Kind(Enum):
    CRYPTO = "crypto"
    EXCLUDED = "excluded"  # stablecoins, stocks, commodities, indexes and so on
    UNCLEAR = "unclear"  # needs a person to decide


@dataclass(frozen=True)
class Contract:
    market_id: str
    base: str
    contract_type: str | None
    underlying_type: str | None


@dataclass(frozen=True)
class PastMember:
    market_id: str
    rank: int
    median_daily_volume: Decimal


@dataclass(frozen=True)
class PastWatchlist:
    month: date
    members: tuple[PastMember, ...]
    # Any of these could make the list if it's crypto. Their ranks are the best
    # possible. If there are any, the list isn't final.
    unclear: tuple[PastMember, ...]


def contract_kind(
    market_id: str, contracts: Mapping[str, Contract], config: UniverseConfig
) -> Kind:
    """SETTLED symbols aren't in today's records, so they're unclear.

    The type isn't copied from the symbol without SETTLED, because that could be
    a different contract.
    """
    contract = contracts.get(market_id)
    base = contract.base if contract else re.sub(r"USDT(SETTLED)*$", "", market_id)
    if base.upper() in config.stable_bases or base.upper() in config.excluded_bases:
        return Kind.EXCLUDED
    if contract is None or not contract.underlying_type or not contract.contract_type:
        return Kind.UNCLEAR
    is_crypto = contract.contract_type == "PERPETUAL" and contract.underlying_type == "COIN"
    return Kind.CRYPTO if is_crypto else Kind.EXCLUDED


def trading_since(volumes: Volumes, as_of: date) -> date | None:
    """When trading last started, using only days before `as_of`.

    None means it didn't trade on the day before, so it's treated as stopped.
    Days with no volume or no candle both count as not trading.
    """
    traded = sorted((d for d, v in volumes.items() if d < as_of and v > 0), reverse=True)
    if not traded or traded[0] != as_of - DAY:
        return None
    start = traded[0]
    for day in traded[1:]:
        if start - day > MAX_PAUSE:
            break
        start = day
    return start


def past_watchlist(
    month: date,
    volumes: Mapping[str, Volumes],
    kinds: Mapping[str, Kind],
    config: UniverseConfig,
) -> PastWatchlist:
    """The top coins by median daily volume over the previous complete days."""
    if month.day != 1:
        raise ValueError("lists are made on the first day of a month")
    window = [month - n * DAY for n in range(1, config.volume_lookback_days + 1)]
    medians: dict[str, Decimal] = {}
    for market_id, history in volumes.items():
        if kinds[market_id] is Kind.EXCLUDED:
            continue
        since = trading_since(history, month)
        if since is None or (month - since).days < config.min_listing_age_days:
            continue
        if any(day not in history for day in window):
            continue
        medians[market_id] = Decimal(median(history[day] for day in window))

    # The symbol breaks ties, so the same data always gives the same list.
    order = sorted(medians, key=lambda market_id: (-medians[market_id], market_id))
    crypto = [m for m in order if kinds[m] is Kind.CRYPTO][: config.size]
    if len(crypto) < config.size:
        raise ValueError(f"{month}: only {len(crypto)} coins qualify; {config.size} are needed")
    # Anything unclear above the last confirmed coin could make the list, even if
    # other unclear contracts turn out not to be crypto.
    above = order[: order.index(crypto[-1])]
    unclear = [m for m in above if kinds[m] is Kind.UNCLEAR]

    def best_rank(market_id: str) -> int:
        """Its rank if it's crypto and no other unclear contract is."""
        return 1 + sum(order.index(m) < order.index(market_id) for m in crypto)

    return PastWatchlist(
        month,
        tuple(PastMember(m, rank, medians[m]) for rank, m in enumerate(crypto, start=1)),
        tuple(PastMember(m, best_rank(m), medians[m]) for m in unclear),
    )


def months(first: date, last: date) -> list[date]:
    """The first day of each month, from first to last, inclusive."""
    found = []
    current = first
    while current <= last:
        found.append(current)
        current = next_month(current)
    return found


def next_month(month: date) -> date:
    return (month.replace(day=1) + 32 * DAY).replace(day=1)


def restarts(volumes: Volumes) -> Sequence[date]:
    """Days when trading started again after a long break, to check for reused symbols."""
    traded = sorted(day for day, volume in volumes.items() if volume > 0)
    return [
        later
        for earlier, later in zip(traded, traded[1:], strict=False)
        if later - earlier > MAX_PAUSE
    ]
