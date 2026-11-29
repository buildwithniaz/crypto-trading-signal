"""Choose the watchlist: top coins by median daily USDT volume, plus fixed ones."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

import ccxt

from signalbot.concurrency import run_limited
from signalbot.config import UniverseConfig
from signalbot.db.repository import Repository
from signalbot.exchange.client import InvalidData, Market, PublicExchange
from signalbot.timeutils import TIMEFRAMES, floor_time

log = logging.getLogger(__name__)
DAY = TIMEFRAMES["1d"]


class UniverseError(RuntimeError):
    """A reliable watchlist could not be built. The previous one stays in use."""


@dataclass(frozen=True)
class Member:
    symbol: str
    rank: int | None
    median_daily_volume: Decimal | None
    reason: str  # ranked, always_include, or ranked+always_include


@dataclass(frozen=True)
class Selection:
    members: list[Member]
    missing: list[str]  # always_include assets without an eligible contract


def is_eligible(market: Market, config: UniverseConfig) -> bool:
    """Active crypto perpetuals only. Applies to always_include too."""
    return (
        market.active
        and market.is_crypto
        and market.base.upper() not in config.stable_bases
        and market.base.upper() not in config.excluded_bases
    )


def is_old_enough(market: Market, config: UniverseConfig, now: datetime) -> bool:
    return market.listed_at is not None and market.listed_at <= now - timedelta(
        days=config.min_listing_age_days
    )


def select(
    markets: Sequence[Market],
    daily_volumes: Mapping[str, Sequence[Decimal]],
    config: UniverseConfig,
    now: datetime,
) -> Selection:
    """Pure selection rules. Coins without every day of volume are not ranked."""
    eligible = {market.symbol: market for market in markets if is_eligible(market, config)}
    medians = {
        symbol: Decimal(median(volumes))
        for symbol, volumes in daily_volumes.items()
        if symbol in eligible
        and is_old_enough(eligible[symbol], config, now)
        and len(volumes) == config.volume_lookback_days
    }
    # The symbol breaks ties, so the same data always gives the same order.
    ranked = sorted(medians, key=lambda symbol: (-medians[symbol], symbol))[: config.size]
    if len(ranked) < config.size:
        raise UniverseError(f"only {len(ranked)} coins qualify; {config.size} are needed")

    members = {
        symbol: Member(symbol, rank, medians[symbol], "ranked")
        for rank, symbol in enumerate(ranked, start=1)
    }
    missing: list[str] = []
    by_base = {market.base.upper(): market for market in eligible.values()}
    for base in config.always_include:
        market = by_base.get(base)
        if market is None:
            missing.append(base)
        elif market.symbol in members:
            ranked_member = members[market.symbol]
            members[market.symbol] = Member(
                market.symbol,
                ranked_member.rank,
                ranked_member.median_daily_volume,
                "ranked+always_include",
            )
        else:
            members[market.symbol] = Member(
                market.symbol, None, medians.get(market.symbol), "always_include"
            )
    return Selection(list(members.values()), missing)


async def refresh_universe(
    exchange: PublicExchange, repo: Repository, config: UniverseConfig, concurrency: int
) -> Selection:
    now = await exchange.server_time()
    markets = await exchange.markets()
    save_markets(repo, exchange.id, markets)

    candidates = [
        market
        for market in markets
        if is_eligible(market, config) and is_old_enough(market, config, now)
    ]
    end = floor_time(now, DAY) - DAY  # the last completed UTC day
    start = end - (config.volume_lookback_days - 1) * DAY
    log.info("%s: checking volume for %d coins", exchange.id, len(candidates))

    volumes: dict[str, list[Decimal]] = {}
    rejected: list[str] = []
    for market, result in await run_limited(
        candidates, concurrency, lambda m: exchange.daily_quote_volumes(m, start, end)
    ):
        if isinstance(result, ccxt.BadSymbol | InvalidData):
            log.warning("%s left out of the ranking: %s", market.symbol, result)
            rejected.append(market.symbol)
        elif isinstance(result, Exception):
            # A missing coin could change the ranking, so don't save a partial one.
            raise UniverseError(f"no volume data for {market.symbol}: {result}") from result
        else:
            if len(result) != config.volume_lookback_days:
                log.warning("%s has only %d days of volume", market.symbol, len(result))
                rejected.append(market.symbol)
            volumes[market.symbol] = list(result.values())

    selection = select(markets, volumes, config, now)
    for base in selection.missing:
        log.error("always-included %s has no eligible contract on %s", base, exchange.id)
    repo.save_snapshot(
        exchange.id,
        now,
        {
            "source": exchange.source,
            "rule": "median daily USDT volume",
            "volume_from": start.isoformat(),
            "volume_to": end.isoformat(),
            "size": config.size,
            "min_listing_age_days": config.min_listing_age_days,
            "candidates": len(candidates),
            "rejected": sorted(rejected),
            "missing_always_include": selection.missing,
        },
        [asdict(member) for member in selection.members],
    )
    log.info("%s: saved a watchlist of %d coins", exchange.id, len(selection.members))
    return selection


def save_markets(repo: Repository, exchange_id: str, markets: Sequence[Market]) -> None:
    """Save current contracts. Ones no longer listed become inactive."""
    if not markets:
        raise UniverseError(f"{exchange_id} returned no markets")
    rows = []
    for market in markets:
        row = asdict(market)
        del row["is_crypto"]
        rows.append({"exchange": exchange_id, **row})
    repo.save_instruments(rows)
    repo.deactivate_missing(exchange_id, [market.symbol for market in markets])
