"""Run collection for every symbol and record the outcome."""

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from signalbot.collector.candles import sync_candles
from signalbot.collector.common import Job, SeriesResult, Totals
from signalbot.concurrency import run_limited
from signalbot.config import AppConfig
from signalbot.db.repository import Repository
from signalbot.exchange.client import Market, PublicExchange
from signalbot.universe.selector import is_eligible, save_markets

log = logging.getLogger(__name__)


class CollectionError(RuntimeError):
    """The run could not start, for example because there is no watchlist yet."""


@dataclass
class RunReport:
    run_id: uuid.UUID
    status: str = "running"
    series: int = 0
    inserted: int = 0
    revised: int = 0
    missing: int = 0
    unavailable: int = 0
    retries: int = 0
    skipped_symbols: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _Task:
    label: str
    work: Callable[[], Awaitable[SeriesResult]]


class Collector:
    def __init__(self, exchange: PublicExchange, repo: Repository, config: AppConfig) -> None:
        self.exchange = exchange
        self.repo = repo
        self.config = config

    async def run(
        self,
        command: str,
        *,
        full: bool,
        days: int | None = None,
        symbols: Sequence[str] | None = None,
        datasets: Sequence[str] = ("candles",),
        retry_unavailable: bool = False,
    ) -> RunReport:
        report = RunReport(self.repo.start_run(command, self.exchange.id))
        retries_before = self.exchange.retrier.retries
        totals = Totals()
        log.info("run=%s %s on %s started", report.run_id, command, self.exchange.id)
        try:
            now = await self.exchange.server_time()
            job = Job(
                exchange=self.exchange,
                repo=self.repo,
                config=self.config.collection,
                run_id=report.run_id,
                now=now,
                full=full,
                history_start=now - timedelta(days=days) if days is not None else None,
                retry_unavailable=retry_unavailable,
                totals=totals,
            )
            targets = await self._targets(symbols, report)
            tasks = self._tasks(job, targets, datasets)
            report.series = len(tasks)
            for task, result in await run_limited(
                tasks, self.config.collection.symbol_concurrency, self._logged(report)
            ):
                if isinstance(result, Exception):
                    report.errors[task.label] = f"{type(result).__name__}: {result}"
                else:
                    report.missing += result.missing
                    report.unavailable += result.unavailable
            if not report.errors:
                report.status = "ok"
            else:
                report.status = "failed" if len(report.errors) == len(tasks) else "partial"
        except BaseException as error:
            # Also Ctrl+C: record it, then let it stop the program.
            report.status = "failed"
            report.errors["run"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            report.inserted = totals.written.inserted
            report.revised = totals.written.revised
            report.retries = self.exchange.retrier.retries - retries_before
            self.repo.finish_run(report.run_id, report.status, _stats(report))
            log.log(
                logging.INFO if report.status == "ok" else logging.ERROR,
                "run=%s %s %s: %s", report.run_id, command, report.status, _stats(report),
            )
        return report

    async def _targets(self, symbols: Sequence[str] | None, report: RunReport) -> list[Market]:
        markets = await self.exchange.markets()
        save_markets(self.repo, self.exchange.id, markets)
        by_symbol = {market.symbol: market for market in markets}
        if symbols:
            unknown = [
                symbol
                for symbol in symbols
                if symbol not in by_symbol
                or not is_eligible(by_symbol[symbol], self.config.universe)
            ]
            if unknown:
                raise CollectionError(f"not eligible on {self.exchange.id}: {unknown}")
            return [by_symbol[symbol] for symbol in symbols]

        members = self.repo.all_members(self.exchange.id)
        if not members:
            raise CollectionError(
                f"no {self.exchange.id} watchlist yet: run 'signalbot universe refresh' first"
            )
        targets = [by_symbol[s] for s in members if s in by_symbol and by_symbol[s].active]
        report.skipped_symbols = sorted(set(members) - {market.symbol for market in targets})
        for symbol in report.skipped_symbols:
            log.warning("run=%s %s is no longer trading; skipped", report.run_id, symbol)
        return targets

    def _tasks(
        self, job: Job, targets: Sequence[Market], datasets: Sequence[str]
    ) -> list[_Task]:
        tasks: list[_Task] = []
        for market in targets:
            symbol = market.symbol
            if "candles" in datasets:
                tasks += [
                    _Task(
                        f"candles {symbol} {timeframe}",
                        lambda s=symbol, t=timeframe: sync_candles(job, s, t),
                    )
                    for timeframe in self.config.collection.timeframes
                ]
        return tasks

    @staticmethod
    def _logged(report: RunReport) -> Callable[[_Task], Awaitable[SeriesResult]]:
        async def work(task: _Task) -> SeriesResult:
            started = datetime.now()
            try:
                result = await task.work()
            except Exception as error:
                log.error(
                    "run=%s %s failed: %s: %s",
                    report.run_id, task.label, type(error).__name__, error,
                )
                raise
            log.info(
                "run=%s %s: new=%d revised=%d missing=%d unavailable=%d (%.1fs)",
                report.run_id, task.label, result.written.inserted, result.written.revised,
                result.missing, result.unavailable, (datetime.now() - started).total_seconds(),
            )
            return result

        return work


def _stats(report: RunReport) -> dict[str, object]:
    return {
        key: value for key, value in vars(report).items() if key not in ("run_id", "status")
    }
