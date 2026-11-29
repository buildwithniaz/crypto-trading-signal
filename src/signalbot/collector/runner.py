"""Run collection for every symbol and record the outcome."""

import logging
import uuid
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from signalbot.collector.candles import sync_candles
from signalbot.collector.common import Job, SeriesResult, Totals
from signalbot.collector.funding import sync_funding
from signalbot.collector.oi_archive import OpenInterestArchive
from signalbot.collector.open_interest import (
    compare_sources,
    sync_archive,
    sync_open_interest,
)
from signalbot.concurrency import run_limited
from signalbot.config import AppConfig
from signalbot.db.repository import Repository
from signalbot.exchange.client import Market, PublicExchange
from signalbot.universe.selector import is_eligible, save_markets

log = logging.getLogger(__name__)

DATASETS = ("candles", "funding", "open_interest")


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
    # Open interest series whose verified archive and API readings can't be combined.
    oi_sources_differ: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Task:
    label: str
    work: Callable[[], Awaitable[SeriesResult]]


class Collector:
    def __init__(
        self,
        exchange: PublicExchange,
        repo: Repository,
        config: AppConfig,
        archive: OpenInterestArchive | None = None,
    ) -> None:
        self.exchange = exchange
        self.archive = archive
        self.repo = repo
        self.config = config

    async def run(
        self,
        command: str,
        *,
        full: bool,
        days: int | None = None,
        symbols: Sequence[str] | None = None,
        datasets: Sequence[str] = DATASETS,
        retry_unavailable: bool = False,
        skip: Collection[str] = (),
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
            targets = [market for market in targets if market.symbol not in skip]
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
            if full and "open_interest" in datasets:
                self._compare_sources(targets, report)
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
            if "funding" in datasets:
                tasks.append(_Task(f"funding {symbol}", lambda s=symbol: sync_funding(job, s)))
            if "open_interest" in datasets:
                timeframes = self._oi_timeframes()
                tasks += [
                    _Task(
                        f"open_interest {symbol} {timeframe}",
                        lambda s=symbol, t=timeframe: sync_open_interest(job, s, t),
                    )
                    for timeframe in timeframes
                ]
                if job.full and self._uses_archive():
                    tasks.append(
                        _Task(
                            f"open_interest archive {symbol}",
                            lambda m=market, t=timeframes: sync_archive(job, self.archive, m, t),
                        )
                    )
        return tasks

    def _oi_timeframes(self) -> list[str]:
        available = self.exchange.capabilities.oi_timeframes
        return [t for t in self.config.collection.open_interest_timeframes if t in available]

    def _uses_archive(self) -> bool:
        return self.archive is not None and self.exchange.capabilities.has_oi_archive

    def _compare_sources(self, targets: Sequence[Market], report: RunReport) -> None:
        if not self._uses_archive():
            return
        for market in targets:
            for timeframe in self._oi_timeframes():
                result = compare_sources(
                    self.repo, self.exchange.id, market.symbol, timeframe, self.exchange.source
                )
                if not result.compatible:
                    report.oi_sources_differ.append(f"{market.symbol} {timeframe}")
                    log.warning(
                        "run=%s %s %s: verified archive and API open interest can't be combined: %s",
                        report.run_id, market.symbol, timeframe, result,
                    )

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
