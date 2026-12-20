"""Command-line entry point."""

import argparse
import asyncio
import logging
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import Engine

from signalbot import stopping
from signalbot.bot.service import run_bot
from signalbot.bot.worker import run_worker
from signalbot.collector.freshness import check_symbol, watchlist_is_fresh
from signalbot.collector.gap_check import check_gaps
from signalbot.collector.history_import import ImportReport, import_history
from signalbot.collector.kline_archive import DailyReport, KlineArchive, download_daily
from signalbot.collector.oi_archive import OpenInterestArchive
from signalbot.collector.oi_verify import ArchiveVerifier, VerifyReport
from signalbot.collector.open_interest import compare_sources
from signalbot.collector.runner import DATASETS, Collector, RunReport
from signalbot.collector.scheduler import Scheduler
from signalbot.config import (
    AppConfig,
    BotDatabaseSettings,
    DatabaseSettings,
    ResearchDatabaseSettings,
    TelegramSettings,
    load_config,
)
from signalbot.db.readonly import require_bot_login
from signalbot.db.repository import Repository
from signalbot.db.session import bot_lock, collector_lock, make_engine
from signalbot.exchange.client import PublicExchange
from signalbot.logging_setup import setup_logging
from signalbot.regime.classifier import Regime
from signalbot.research.hold_run import hold_baselines
from signalbot.research.round2_run import GROUPING, NOTE, PLAN, develop_round_2
from signalbot.research.run import develop
from signalbot.scanner.scan import ScanResult, scan
from signalbot.universe.build import (
    build_past_universe,
    require_final,
    save_watchlists,
    wanted_months,
)
from signalbot.universe.selector import refresh_universe
from signalbot.version import CodeVersion, code_version, last_change

log = logging.getLogger(__name__)


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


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
    selection = argparse.ArgumentParser(add_help=False)
    selection.add_argument(
        "--symbols", nargs="+", help="for example BTC/USDT:USDT (default: the watchlist)"
    )
    selection.add_argument(
        "--datasets", nargs="+", choices=DATASETS, default=DATASETS, help="default: all"
    )

    universe = commands.add_parser("universe", help="manage the watchlist")
    actions = universe.add_subparsers(dest="action", required=True)
    actions.add_parser("refresh", parents=[database], help="select and save a new watchlist")

    backfill = commands.add_parser(
        "backfill",
        parents=[database, selection],
        help="fetch all missing history; safe to repeat",
    )
    backfill.add_argument(
        "--days", type=_positive_int, help="days of history (default: from settings)"
    )
    commands.add_parser(
        "update", parents=[database, selection], help="continue from the newest saved data"
    )

    gaps = commands.add_parser("gaps", help="find or repair missing data")
    actions = gaps.add_subparsers(dest="action", required=True)
    actions.add_parser("check", parents=[database], help="check saved data; downloads none")
    repair = actions.add_parser(
        "repair", parents=[database, selection], help="fetch only what is missing"
    )
    repair.add_argument(
        "--retry-unavailable",
        action="store_true",
        help="also retry gaps already confirmed as unavailable",
    )

    interest = commands.add_parser("oi", help="open interest archive tools")
    actions = interest.add_subparsers(dest="action", required=True)
    verify = actions.add_parser(
        "verify",
        parents=[database],
        help="check the archive's times and save corrected readings for clear days",
    )
    verify.add_argument("--symbols", nargs="+", help="default: the watchlist")
    verify.add_argument(
        "--recheck", action="store_true", help="replace all earlier results for these coins"
    )

    history = commands.add_parser("history", help="rebuild past watchlists")
    actions = history.add_subparsers(dest="action", required=True)
    actions.add_parser(
        "download-daily", help="download all missing daily candles; safe to repeat"
    )
    actions.add_parser(
        "checkpoint",
        help="show past watchlists and the download size; downloads and saves nothing",
    )
    actions.add_parser(
        "save-lists", help="save the final watchlists from before the holdout"
    )
    actions.add_parser(
        "download-15m",
        help="download 15m candles and funding from before the holdout; safe to repeat",
    )
    commands.add_parser(
        "buy-and-hold",
        help="run and log only the buy-and-hold baselines, with data from before the holdout",
    )
    commands.add_parser(
        "develop",
        help="run every development backtest and write the report; no holdout data",
    )
    commands.add_parser(
        "develop-round-2",
        help="run round 2's H1 and H3 once and write their report; needs the user's approval",
    )
    commands.add_parser(
        "scan", help="print setups on the latest closed 15m bar; sends nothing"
    )
    commands.add_parser(
        "bot", help="run the Telegram bot until Ctrl+C; it never places orders"
    )
    worker = commands.add_parser("bot-worker", help="used by the bot; don't run it yourself")
    worker.add_argument("job", choices=["scan", "summary"])
    commands.add_parser("status", parents=[database], help="show data, gaps and freshness")
    commands.add_parser("run", parents=[database], help="keep data current until Ctrl+C")
    return parser


def _print_report(report: RunReport) -> int:
    print(
        f"{report.status}: {report.series} series, {report.inserted} new, "
        f"{report.revised} revised, {report.missing} missing, "
        f"{report.unavailable} unavailable, {report.retries} retries"
    )
    for label, error in report.errors.items():
        print(f"  {label}: {error}")
    if report.oi_sources_differ:
        print("  archive and API open interest not combinable:", report.oi_sources_differ)
    return 0 if report.status == "ok" else 1


def _print_verification(report: VerifyReport) -> int:
    days = ", ".join(f"{result}: {count}" for result, count in sorted(report.days.items()))
    print(
        f"{report.status}: {report.coins} coins; days by shift: {days or 'nothing new'}; "
        f"{report.readings} new readings, {report.conflicts} conflicts"
    )
    for day, reason in report.excluded.items():
        print(f"  now excluded for every coin: {day}: {reason}")
    for symbol, error in report.errors.items():
        print(f"  {symbol}: {error}")
    return 0 if report.status == "ok" else 1


def _print_gaps(repo: Repository, exchange_id: str) -> None:
    gaps = repo.gaps(exchange_id)
    counts = Counter((gap.dataset, gap.source, gap.timeframe, gap.status) for gap in gaps)
    print(f"Gaps: {len(gaps)}")
    for (dataset, source, timeframe, status), count in sorted(counts.items()):
        print(" ", *filter(None, (dataset, source, timeframe, f"{status}:")), count)


async def _universe_refresh(
    exchange: PublicExchange, repo: Repository, config: AppConfig
) -> int:
    selection = await refresh_universe(
        exchange, repo, config.universe, config.collection.symbol_concurrency
    )
    for member in selection.members:
        volume = member.median_daily_volume
        millions = f"{volume / 1_000_000:>9,.0f}M" if volume is not None else "        -"
        print(f"{member.rank or '-':>3} {member.symbol:<22} {millions}  {member.reason}")
    return 1 if selection.missing else 0


async def _status(exchange: PublicExchange, repo: Repository, config: AppConfig) -> int:
    """Read-only. Exit code 1 means something is stale or can't be combined."""
    now = await exchange.server_time()
    print(f"{exchange.id} at {now:%Y-%m-%d %H:%M:%S} UTC (exchange time)")

    snapshot = repo.latest_snapshot(exchange.id)
    if snapshot is None:
        print("Watchlist: none. Run 'signalbot universe refresh'.")
        return 1
    as_of, symbols = snapshot
    healthy = watchlist_is_fresh(as_of, config.freshness, now)
    print(
        f"Watchlist: {len(symbols)} coins, {as_of:%Y-%m-%d %H:%M}, "
        f"{'fresh' if healthy else 'STALE'}"
    )

    results = [
        result
        for symbol in symbols
        for result in check_symbol(repo, config, exchange.id, symbol, now)
    ]
    stale = [result for result in results if not result.fresh]
    healthy &= not stale
    print(f"Series: {len(results) - len(stale)} fresh, {len(stale)} stale")
    for result in stale:
        series = result.series
        print(f"  STALE {series.dataset} {series.symbol} {series.timeframe}: {result.latest}")

    if exchange.capabilities.has_oi_archive:
        comparisons = {
            f"{symbol} {timeframe}": compare_sources(
                repo, exchange.id, symbol, timeframe, exchange.source
            )
            for symbol in symbols
            for timeframe in config.collection.open_interest_timeframes
        }
        compatible = sum(result.compatible for result in comparisons.values())
        healthy &= compatible == len(comparisons)
        print(f"Verified archive and API open interest: {compatible} of {len(comparisons)} combinable")
        for label, comparison in comparisons.items():
            if not comparison.compatible:
                print(f"  NOT COMBINABLE {label}: {comparison}")

    _print_gaps(repo, exchange.id)
    print("Recent runs:")
    for run in repo.recent_runs(exchange.id, 5):
        print(
            f"  {run.started_at:%Y-%m-%d %H:%M:%S} {run.command} {run.status} "
            f"new={run.stats.get('inserted', '-')} revised={run.stats.get('revised', '-')}"
        )
    return 0 if healthy else 1


def _print_scan(result: ScanResult) -> int:
    print(f"Scan at {result.decision_time:%Y-%m-%d %H:%M} UTC")
    print("Research only: no strategy has been approved, and these aren't recommendations.")
    for item in result.candidates:
        oi = f"OI {item.oi_status}"
        if item.oi_until:
            oi += f" until {item.oi_until:%Y-%m-%d %H:%M} ({item.oi_source})"
        print(
            f"{item.symbol} {item.direction} {item.strategy} {item.variant}: "
            f"close {item.price:g}, stop {item.stop:g}, regime {Regime(item.regime).name}\n"
            f"  data: candles until {item.candles_until:%Y-%m-%d %H:%M} ({item.candles_source}), "
            f"funding until {item.funding_until:%Y-%m-%d %H:%M} ({item.funding_source}), {oi}"
        )
    if not result.candidates:
        print("No setups.")
    for symbol, why in result.skipped.items():
        print(f"  not scanned: {symbol}: {why}")
    return 1 if result.skipped else 0


async def _exchange_time(config: AppConfig) -> datetime:
    async with PublicExchange(config.exchange.primary, config.retry) as exchange:
        return await exchange.server_time()


def _scan(config: AppConfig) -> int:
    """Uses only the research login, so it can't read the original open interest."""
    database = ResearchDatabaseSettings()
    setup_logging(config.logging, [database.password.get_secret_value()])
    engine = make_engine(database.url())
    try:
        now = asyncio.run(_exchange_time(config))
        return _print_scan(scan(engine, config, config.exchange.primary, now))
    except Exception:
        log.exception("scan failed")
        return 1
    finally:
        engine.dispose()


def _print_daily(report: DailyReport) -> int:
    print(
        f"{'complete' if report.complete else 'INCOMPLETE'}: {report.symbols} symbols, "
        f"{report.files} files, {report.new_files} new "
        f"({report.new_bytes / 1e6:.1f} MB, {report.new_candles} candles)"
    )
    for label, error in report.errors.items():
        print(f"  {label}: {error}")
    return 0 if report.complete else 1


def _print_import(report: ImportReport) -> int:
    print(
        f"{'complete' if report.complete else 'INCOMPLETE'}: {report.symbols} coins, "
        f"{report.files} files, {report.new_files} new ({report.new_bytes / 1e6:.1f} MB), "
        f"{report.new_rows['15m']} candles and {report.new_rows['funding']} settlements"
    )
    print(f"Funding gaps recorded, none filled: {report.gaps}")
    for path, count in sorted(report.too_early.items()):
        print(f"  left out {count} rows from before the coin's start date: {path}")
    for item in sorted(report.gap_left_out):
        print(f"  left out a June 2026 gap settlement: {item}")
    for label, error in report.errors.items():
        print(f"  {label}: {error}")
    return 0 if report.complete else 1


async def _checkpoint(archive: KlineArchive, engine: Engine, config: AppConfig) -> int:
    """Everything here is from before the holdout."""
    result = build_past_universe(
        engine, config.exchange.primary, config.universe, config.past_watchlists
    )
    print(f"Lists: {len(result.lists)}, {result.lists[0].month} to {result.lists[-1].month}")
    print(f"Coins on at least one list: {len(result.listed)}")
    print(f"Contracts that need a decision: {len(result.unclear)}")
    for market_id, found in result.unclear.items():
        ranks = [m.rank for w in result.lists for m in w.unclear if m.market_id == market_id]
        print(f"  {market_id}: {len(found)} month(s) from {found[0]}, best rank {min(ranks)}")
    print(f"Months with two symbols of the same coin: {len(result.overlaps)}")
    for month, item in result.overlaps:
        print(f"  {month}: kept {item.kept}, left out {item.dropped}")
    reused = result.reused()
    print(f"Symbols that may have been reused: {len(reused)}")
    for market_id, days in reused.items():
        print(f"  {market_id}: {', '.join(day.isoformat() for day in days)}")
    require_final(result, config.past_watchlists)
    print("The lists are final.")

    wanted = wanted_months(result.listed)
    count = size = 0
    for market_id, months in wanted.items():
        for files in (
            await archive.files(market_id, "15m", *months),
            await archive.funding_files(market_id, *months),
        ):
            count += len(files)
            size += sum(file.size for file in files)
    print(f"To download: {len(wanted)} coins, {count} files, {size / 1e6:.0f} MB")
    print(f"Months: {min(m[0] for m in wanted.values())} to {max(m[1] for m in wanted.values())}")
    return 0


async def _history(args: argparse.Namespace, engine: Engine, config: AppConfig) -> int:
    limit = config.collection.archive_concurrency
    async with KlineArchive(config.retry, limit) as archive:
        if args.action == "download-daily":
            return _print_daily(await download_daily(archive, engine, limit))
        if args.action == "checkpoint":
            return await _checkpoint(archive, engine, config)

        decisions = config.past_watchlists
        result = build_past_universe(
            engine, config.exchange.primary, config.universe, decisions
        )
        if args.action == "save-lists":
            print(f"Saved {save_watchlists(engine, result, decisions)} list entries")
            return 0
        require_final(result, decisions)
        valid_from = {item.market_id: item.day for item in decisions.valid_from}
        return _print_import(
            await import_history(
                archive, engine, wanted_months(result.listed), valid_from, limit
            )
        )


def _research(
    config: AppConfig, work: Callable[[Engine, AppConfig, CodeVersion], Path]
) -> int:
    """Uses only the research login. It can't read the holdout."""
    database = ResearchDatabaseSettings()
    setup_logging(config.logging, [database.password.get_secret_value()])
    engine = make_engine(database.url())
    try:
        print(f"Report saved: {work(engine, config, code_version())}")
        return 0
    except Exception:
        log.exception("research run failed")
        return 1
    finally:
        engine.dispose()


def _bot(config: AppConfig) -> int:
    """Uses only the bot's own login. Its worker uses the research login."""
    try:
        settings, database = TelegramSettings(), BotDatabaseSettings()
    except ValidationError as error:
        # The names only, because the values are secret.
        names = {str(item["loc"][0]) for item in error.errors() if item["loc"]}
        print(f"Missing or wrong in .env for the bot: {', '.join(sorted(names)) or 'IDs'}")
        return 1
    secrets = [*settings.secrets(), database.password.get_secret_value()]
    logging_config = config.logging.model_copy(update={"file": config.telegram.log_file})
    setup_logging(logging_config, secrets)
    engine = make_engine(database.url())
    try:
        require_bot_login(engine)
        with bot_lock(engine) as check_lock:
            stopping.clear("bot")
            asyncio.run(run_bot(config, settings, engine, check_lock))
        stopping.clear("bot")
        return 0  # stopped by a request
    except KeyboardInterrupt:
        log.info("the bot was stopped")
        return 130
    except Exception:
        log.exception("the bot stopped")
        return 1
    finally:
        engine.dispose()


async def _execute(
    args: argparse.Namespace,
    config: AppConfig,
    repo: Repository,
    check_lock: Callable[[], None] | None,
) -> int:
    exchange_id = args.exchange or config.exchange.primary
    async with (
        PublicExchange(exchange_id, config.retry) as exchange,
        OpenInterestArchive(config.retry, config.collection.archive_concurrency) as archive,
    ):
        if args.command == "status":
            return await _status(exchange, repo, config)
        if args.command == "universe":
            return await _universe_refresh(exchange, repo, config)
        if args.command == "gaps" and args.action == "check":
            now = await exchange.server_time()
            print(f"Checked {check_gaps(repo, config.collection, exchange_id, now)} series")
            _print_gaps(repo, exchange_id)
            return 0

        if args.command == "oi":
            verifier = ArchiveVerifier(exchange, archive, repo, config)
            return _print_verification(
                await verifier.run(symbols=args.symbols, recheck=args.recheck)
            )

        collector = Collector(exchange, repo, config, archive)
        if args.command == "run":
            assert check_lock is not None
            stopping.clear("collector")
            # Sleeps are the only place it stops, so it never stops mid-update.
            await Scheduler(collector, check_lock, sleep=stopping.stoppable_sleep("collector")).run()
            return 1  # not reached: run() only ends by raising an error

        options = {"symbols": args.symbols, "datasets": args.datasets}
        if args.command == "backfill":
            days = args.days or config.collection.history_days
            report = await collector.run("backfill", full=True, days=days, **options)
        elif args.command == "update":
            report = await collector.run("update", full=False, **options)
        else:
            report = await collector.run(
                "gaps repair", full=True, retry_unavailable=args.retry_unavailable, **options
            )
        return _print_report(report)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config()
    if args.command == "config":
        print(config.model_dump_json(indent=2))
        return 0

    if args.command == "bot":
        return _bot(config)
    if args.command == "bot-worker":
        return run_worker(args.job, config)
    if args.command == "scan":
        return _scan(config)
    if args.command == "develop":
        return _research(config, develop)
    if args.command == "develop-round-2":
        return _research(
            config,
            lambda *arguments: develop_round_2(
                *arguments, last_change(PLAN), last_change(NOTE), last_change(GROUPING)
            ),
        )
    if args.command == "buy-and-hold":
        return _research(config, hold_baselines)

    database = DatabaseSettings()
    setup_logging(config.logging, [database.password.get_secret_value()])
    engine = make_engine(database.url())
    repo = Repository(engine)
    try:
        if args.command == "status":  # read-only, so it works while the collector runs
            return asyncio.run(_execute(args, config, repo, None))
        with collector_lock(engine) as check_lock:
            if abandoned := repo.close_abandoned_runs():
                log.warning("marked %d interrupted run(s) as failed", abandoned)
            if args.command == "history":
                return asyncio.run(_history(args, engine, config))
            return asyncio.run(_execute(args, config, repo, check_lock))
    except KeyboardInterrupt:
        log.info("stopped; saved data is kept and the next run will continue from it")
        return 130
    except stopping.StopRequested:
        stopping.clear("collector")
        log.info("stopped by request; saved data is kept and the next run will continue from it")
        return 0
    except Exception:
        log.exception("%s failed", args.command)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
