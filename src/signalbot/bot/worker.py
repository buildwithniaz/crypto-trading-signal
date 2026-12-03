"""Runs each scan and summary in its own process, so its memory is freed afterwards.

The process uses the read-only research login. Its only output is one JSON
result. Its logs go to the bot, which adds them to its own log.
"""

import asyncio
import logging
import os
import sys
import threading
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import TypeAdapter
from sqlalchemy import Engine

from signalbot.bot.data import load_ranked
from signalbot.collector.freshness import watchlist_is_fresh
from signalbot.config import PROJECT_ROOT, AppConfig, ResearchDatabaseSettings
from signalbot.db.readonly import require_research_login
from signalbot.db.session import make_engine
from signalbot.exchange.client import PublicExchange
from signalbot.logging_setup import setup_logging
from signalbot.scanner.market_view import MarketView, live_market_view
from signalbot.timeutils import TIMEFRAMES, floor_time
from signalbot.scanner import t6
from signalbot.scanner.live_scan import scan_trends_live
from signalbot.scanner.scan import ScanResult

log = logging.getLogger(__name__)

Job = Literal["scan", "summary"]
SCAN: TypeAdapter[ScanResult] = TypeAdapter(ScanResult)
VIEW: TypeAdapter[MarketView] = TypeAdapter(MarketView)
MAX_LOG = 4000


class WorkerFailed(RuntimeError):
    """The process stopped, took too long or gave a result that can't be used."""


async def run_process(command: Sequence[str], timeout: float) -> bytes:
    """Its output. The process is always stopped before this returns."""
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=PROJECT_ROOT,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        output, errors = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError as error:
        raise WorkerFailed(f"stopped after {timeout:g} seconds") from error
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if errors:
        log.info("worker: %s", errors.decode("utf-8", "replace")[-MAX_LOG:].strip())
    if process.returncode != 0:
        raise WorkerFailed(f"exit code {process.returncode}")
    return output


class Worker:
    def __init__(self, timeout: float) -> None:
        self._timeout = timeout
        # One at a time, to limit memory use.
        self._lock = asyncio.Lock()

    async def scan(self) -> ScanResult:
        return SCAN.validate_json(await self._run("scan"))

    async def summary(self) -> MarketView:
        return VIEW.validate_json(await self._run("summary"))

    async def _run(self, job: Job) -> bytes:
        async with self._lock:
            command = [sys.executable, "-m", "signalbot.cli", "bot-worker", job]
            return await run_process(command, self._timeout)


async def _exchange_time(config: AppConfig) -> datetime:
    async with PublicExchange(config.exchange.primary, config.retry) as exchange:
        return await exchange.server_time()


def _scan(engine: Engine, config: AppConfig, exchange: str, now: datetime) -> ScanResult:
    """Every strategy under observation. A stale watchlist means no signals."""
    decision_time = floor_time(now, TIMEFRAMES["15m"])
    saved = load_ranked(engine, exchange)
    if saved is None:
        return ScanResult(decision_time, skipped={"all": "no watchlist"})
    as_of, ranked = saved
    if not watchlist_is_fresh(as_of, config.freshness, now):
        return ScanResult(decision_time, skipped={"all": "the watchlist is old"})
    found = scan_trends_live(engine, config, exchange, now, ranked, config.telegram.strategies)
    if t6.NAME in config.telegram.strategies and t6.is_rebalance(found.decision_time):
        portfolio = t6.scan_t6_live(engine, config, exchange, now, ranked)
        if portfolio.decision_time != found.decision_time:
            raise ValueError("the two scans used different times")
        found.candidates.extend(portfolio.candidates)
        found.skipped.update(
            {f"{t6.NAME} {symbol}": why for symbol, why in portfolio.skipped.items()}
        )
    return found


def run_worker(job: Job, config: AppConfig) -> int:
    """Runs inside the worker process."""
    # On Windows, a stopped launcher may leave its Python process running, so
    # this process also has its own time limit.
    limit = threading.Timer(config.telegram.scan_timeout_seconds + 5, os._exit, [3])
    limit.daemon = True
    limit.start()

    database = ResearchDatabaseSettings()
    setup_logging(config.logging, [database.password.get_secret_value()], to_file=False)
    engine = make_engine(database.url())
    try:
        require_research_login(engine)
        exchange = config.exchange.primary
        now = asyncio.run(_exchange_time(config))
        if job == "scan":
            found = _scan(engine, config, exchange, now)
            output = SCAN.dump_json(found)
        else:
            output = VIEW.dump_json(live_market_view(engine, config, exchange, now))
        sys.stdout.buffer.write(output)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        log.exception("%s failed", job)
        return 1
    finally:
        limit.cancel()
        engine.dispose()
