"""Command-line entry point."""

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence

from signalbot.config import AppConfig, DatabaseSettings, load_config
from signalbot.db.repository import Repository
from signalbot.db.session import collector_lock, make_engine
from signalbot.exchange.client import PublicExchange
from signalbot.logging_setup import setup_logging
from signalbot.universe.selector import refresh_universe

log = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="signalbot", description="Signal-only crypto research assistant"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("config", help="validate and print the settings (no secrets)")

    database = argparse.ArgumentParser(add_help=False)
    database.add_argument(
        "--exchange",
        choices=["binanceusdm", "bybit", "okx"],
        help="use a fallback exchange; its data is stored separately",
    )
    universe = commands.add_parser("universe", help="manage the watchlist")
    actions = universe.add_subparsers(dest="action", required=True)
    actions.add_parser("refresh", parents=[database], help="select and save a new watchlist")
    return parser


async def _universe_refresh(config: AppConfig, repo: Repository, exchange_id: str) -> int:
    async with PublicExchange(exchange_id, config.retry) as exchange:
        selection = await refresh_universe(
            exchange, repo, config.universe, config.collection.symbol_concurrency
        )
    for member in selection.members:
        volume = member.median_daily_volume
        millions = f"{volume / 1_000_000:>9,.0f}M" if volume is not None else "        -"
        print(f"{member.rank or '-':>3} {member.symbol:<22} {millions}  {member.reason}")
    return 1 if selection.missing else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config()
    if args.command == "config":
        print(config.model_dump_json(indent=2))
        return 0

    database = DatabaseSettings()
    setup_logging(config.logging, [database.password.get_secret_value()])
    exchange_id = args.exchange or config.exchange.primary
    engine = make_engine(database.url())
    try:
        with collector_lock(engine):
            return asyncio.run(_universe_refresh(config, Repository(engine), exchange_id))
    except Exception:
        log.exception("%s failed", args.command)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
