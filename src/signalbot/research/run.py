"""Load the development data, run step 9 and write its report."""

import hashlib
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from signalbot.config import PROJECT_ROOT, AppConfig
from signalbot.marketdata.candles import load_candles
from signalbot.marketdata.funding import load_funding
from signalbot.marketdata.history import (
    EVERY_COIN,
    Excluded,
    load_excluded_candles,
    load_history_candles,
    load_history_funding,
    load_past_watchlists,
    load_symbols,
)
from signalbot.marketdata.oi import OpenInterestReader
from signalbot.marketdata.scope import development_scope
from signalbot.research.buyhold import HoldResult, buy_and_hold
from signalbot.research.compare_runs import (
    FIRST_COMMIT,
    FIRST_REPORT,
    RunComparison,
    load_run,
    positive_folds,
)
from signalbot.research.dataset import Dataset, build_dataset
from signalbot.research.dev_report import (
    ExtraResult,
    diagnostic,
    fill_checks,
    rule_variants,
    sections,
    strategy_results,
    summary,
)
from signalbot.research.develop import RunInfo, Study, StrategyStudy
from signalbot.research.fingerprint import data_fingerprint, settings_fingerprint
from signalbot.research.metrics import Period, calculate
from signalbot.research.report import DataSource, Report, table, write_report
from signalbot.research.trials import TRIAL_LOG, Trial, TrialLog
from signalbot.research.walkforward import (
    DEVELOPMENT_END,
    DEVELOPMENT_START,
    Filter,
    chosen_signals,
    make_folds,
    run_test,
)
from signalbot.setups.library import STRATEGIES
from signalbot.version import CodeVersion

log = logging.getLogger(__name__)

REPORT = PROJECT_ROOT / "docs" / "phase-2-development-report.md"
TRAINING_SCORES = REPORT.with_name(f"{REPORT.stem}-training-scores.csv")
BTC = "BTCUSDT"
ALWAYS_INCLUDED = ("TAO/USDT:USDT", "SOL/USDT:USDT", "LINK/USDT:USDT", "SUI/USDT:USDT")
API_BTC = "BTC/USDT:USDT"
# The first fold after our API candles have had 100 days of warm-up.
API_FIRST_TEST = pd.Timestamp("2025-06-01", tz="UTC")

SURVIVORSHIP = (
    "The main results use past watchlists, rebuilt each month using only earlier volume. "
    "They include coins that later faded or were delisted. Some bias can remain: contract "
    "types come from today's records (plus the user's decisions on five contracts), fees "
    "and rules are today's, and it covers only Binance USDT perpetuals. **The open interest "
    "groups cover only today's 21 coins, so they're still biased.** The always-included "
    "coins were chosen with hindsight, so they're reported separately."
)


class UncommittedCode(RuntimeError):
    """Real results need committed code, so they can be reproduced."""


def develop(engine, config: AppConfig, code: CodeVersion) -> Path:  # noqa: ANN001
    """Uses only the research login, and only data from before the holdout."""
    if code.uncommitted_changes:
        raise UncommittedCode("commit the code before running real backtests")
    trials = TrialLog(TRIAL_LOG)
    # The report needs these at the end, so check them before the long run.
    first_report = (REPORT.parent / FIRST_REPORT).read_text(encoding="utf-8")
    positive_folds(first_report)
    load_run(trials.entries(), FIRST_COMMIT)

    exchange = config.exchange.primary
    scope = development_scope()
    lists = load_past_watchlists(engine, scope)
    expected = {month.date() for month in pd.date_range(
        DEVELOPMENT_START, DEVELOPMENT_END, freq="MS", inclusive="left")}  # fmt: skip
    if set(lists) != expected:
        raise RuntimeError("the saved watchlists don't cover every development month")
    coins = sorted({coin for members in lists.values() for coin in members} | {BTC})
    bad_candles = load_excluded_candles()
    candles = load_history_candles(engine, coins, scope, bad_candles)
    funding = load_history_funding(engine, coins, scope)
    empty = [coin for coin in coins if candles[coin].empty or funding[coin].rates.empty]
    if empty:
        raise RuntimeError(f"no candles or funding for {', '.join(empty)}")

    excluded = [item.day for item in config.open_interest.excluded_days]
    interest = OpenInterestReader(engine, exchange, excluded).load(scope)
    symbols = load_symbols(engine, exchange)
    oi_symbols = {c: symbols[c] for c in coins if symbols.get(c) in interest.symbols}
    log.info("%d coins, %d with open interest", len(coins), len(oi_symbols))

    data_hash = data_fingerprint(candles, funding)
    sources = [
        _source("15m candles (30m, 1h and 4h are built from them)", candles),
        DataSource(
            "Funding settlements", "data.binance.vision monthly fundingRate",
            min(h.rates.index[0] for h in funding.values()),
            max(h.rates.index[-1] for h in funding.values()),
        ),
        DataSource(
            f"Open interest ({len(oi_symbols)} listed coins)",
            "verified archive and Binance API, 30m, lagged 15 minutes",
            interest.first, interest.last,
        ),
    ]  # fmt: skip
    strategies = list(STRATEGIES.values())
    data = build_dataset(
        candles, funding, lists, strategies,
        start=DEVELOPMENT_START, end=DEVELOPMENT_END, btc=BTC,
        block_alt_longs=config.regime.block_alt_longs_in_btc_downtrend,
        open_interest=interest, oi_symbols=oi_symbols,
    )  # fmt: skip
    del candles

    info = RunInfo(
        rules=code.rules,
        settings=settings_fingerprint(config.backtest, config.regime),
        details={
            "commit": code.commit,
            "data": data_hash,
            "oi_data": interest.fingerprint(),
            "watchlists": _lists_hash(lists),
            "data_until": scope.end.isoformat(),
        },
    )
    study = Study(data, config.backtest, trials, info, frozenset(oi_symbols))
    studies = [study.run(strategy) for strategy in strategies]
    test_start, test_end = study.folds[0].test.start, study.folds[-1].test.end
    holds = _holds(data, lists, config, test_start, test_end)

    extra, api_source, api_hash = _always_included(
        engine, config, studies, trials, info
    )
    entries = trials.entries()
    comparison = RunComparison(
        load_run(entries, FIRST_COMMIT),
        load_run(entries, code.commit),
        strategies,
        study.folds,
        {time for times in bad_candles.values() for time in times},
        first_report,
    )
    report = Report(
        title="Phase 2 development report",
        purpose="Walk-forward tests before the holdout. Development results only.",
        generated=datetime.now(UTC),
        data_as_of=scope.end,
        code=code,
        settings=info.settings,
        data=data_hash,
        sources=[*sources, api_source],
        survivorship=SURVIVORSHIP,
        trials=trials.counts(),
        strategies=strategy_results(studies, data.markets, config.backtest),
        warnings=_warnings(data, studies, bad_candles),
        summary=[
            *_two_runs(),
            *summary(studies, holds, rule_variants(trials)),
            *diagnostic(studies),
        ],
        sections=[
            *sections(studies, extra),
            *fill_checks(studies),
            *comparison.sections({s.strategy.name: s.checks for s in studies}),
            *_list_check(studies),
            *_excluded(bad_candles),
            "## Other fingerprints",
            "",
            f"- **Open interest:** `{info.details['oi_data'][:12]}`",
            f"- **Watchlists:** `{info.details['watchlists'][:12]}`",
            f"- **API data for always-included coins:** `{api_hash[:12]}`",
            "",
        ],
    )
    write_report(report, REPORT)
    TRAINING_SCORES.write_text(comparison.training_csv(), encoding="utf-8", newline="\n")
    return REPORT


def _two_runs() -> list[str]:
    return [
        "## This is the second run",
        "",
        f"**The first run was invalid** (commit `{FIRST_COMMIT}`). "
        f"[Its report]({FIRST_REPORT}) is kept, with a notice. It had two bugs:",
        "",
        "1. **Slippage after missing candles:** on the first candle after a missing one, "
        "conditions just before the fill were unknown. The code then used its 50% safety limit "
        "as if it were real slippage. One B-1h trade lost 15.8R, including 14.6R from slippage. "
        "Training, variant choices and random entries could also be affected.",
        "2. **Buy-and-hold:** funding for coins it didn't hold could turn the whole result "
        "into `nan`. No strategy backtest uses that code.",
        "",
        "**The fixes:** for fills only, unknown conditions now use their latest known values "
        "from before the fill. If the fill candle's range is unknown, it's measured from the "
        "last traded close before that candle. If no ATR has ever been known, the range isn't "
        "estimated, so a fill that had the 50% limit for that reason still does. **Entry decisions "
        "haven't changed:** unknown conditions still stop an entry. Buy-and-hold now ignores "
        "funding for coins it doesn't hold, and refuses any result that isn't a finite number. "
        "It also uses the same slippage fix.",
        "",
        "**These fixes were made after seeing the first run's results, and the slippage fix "
        "could improve them.** So all 88 rule variants were counted again, for 176 in total. "
        "No setups, filters, settings or promotion rules changed. "
        '"Comparing the two runs", near the end, shows both runs\' results.',
        "",
    ]


def _source(name: str, candles: Mapping[str, pd.DataFrame]) -> DataSource:
    return DataSource(
        name,
        "data.binance.vision monthly klines",
        min(frame.index[0] for frame in candles.values()),
        max(frame.index[-1] for frame in candles.values()),
    )


def _lists_hash(lists: Mapping[date, Sequence[str]]) -> str:
    content = repr([(month.isoformat(), list(lists[month])) for month in sorted(lists)])
    return hashlib.sha256(content.encode()).hexdigest()


def _holds(
    data: Dataset,
    lists: Mapping[date, Sequence[str]],
    config: AppConfig,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, HoldResult]:
    first = {min(m for m in lists if pd.Timestamp(m, tz="UTC") >= start): [BTC]}
    return {
        "BTC": buy_and_hold(data.markets, first, config.backtest, start, end),
        "Each month's watchlist, equal amounts": buy_and_hold(
            data.markets, lists, config.backtest, start, end
        ),
    }


def _always_included(
    engine,  # noqa: ANN001
    config: AppConfig,
    studies: Sequence[StrategyStudy],
    trials: TrialLog,
    info: RunInfo,
) -> tuple[list[ExtraResult], DataSource, str]:
    """Uses the main choices, so nothing is chosen using these coins' results."""
    scope, exchange = development_scope(), config.exchange.primary
    coins = [API_BTC, *ALWAYS_INCLUDED]
    candles = load_candles(engine, exchange, coins, "15m", scope)
    funding = load_funding(engine, exchange, coins, scope)
    folds = [fold for fold in make_folds() if fold.test.start >= API_FIRST_TEST]
    months = pd.date_range(folds[0].test.start, folds[-1].test.end, freq="MS", inclusive="left")
    data = build_dataset(
        candles, funding, {m.date(): ALWAYS_INCLUDED for m in months},
        [study.strategy for study in studies],
        start=DEVELOPMENT_START, end=DEVELOPMENT_END, btc=API_BTC,
        block_alt_longs=config.regime.block_alt_longs_in_btc_downtrend,
    )  # fmt: skip
    found_hash = data_fingerprint(candles, funding)
    period = Period(folds[0].test.start, folds[-1].test.end)
    found = []
    for study in studies:
        choices = [c for c in study.choices if c.fold.test.start >= API_FIRST_TEST]
        trial = Trial(
            study.strategy.name, "always-included coins", Filter.NONE.value, info.rules,
            info.settings,
        )  # fmt: skip
        details = {**info.details, "purpose": "always-included coins", "data": found_hash}
        with trials.record(trial, details) as result:
            signals = chosen_signals(data, study.strategy, choices)
            outcome = run_test(data, study.strategy, signals, folds, config.backtest)
            metrics = calculate(outcome.trades, outcome.equity, period)
            result |= {
                "trades": metrics.trades,
                "expectancy_r": metrics.expectancy_r,
                # Only for checking the results.
                "highest_slippage": max(
                    (trade.highest_slippage for trade in outcome.trades), default=None
                ),
            }
        found.append(ExtraResult(study.strategy.name, metrics))
    source = DataSource(
        "Candles and funding for always-included coins",
        f"{exchange}:rest (saved by the collector)",
        min(frame.index[0] for frame in candles.values()),
        max(frame.index[-1] for frame in candles.values()),
    )
    return found, source, found_hash


# Using API volume instead of archive volume would swap these two on this list.
# Found before any backtest. The saved list was kept, because it follows the rule.
UNCERTAIN_LIST = (2023, 12)
UNCERTAIN_COINS = ("DOTUSDT", "SUIUSDT")


def _list_check(studies: Sequence[StrategyStudy]) -> list[str]:
    """How many main trades used the uncertain list entry."""
    rows = []
    for study in studies:
        for coin in UNCERTAIN_COINS:
            count = sum(
                trade.entry.symbol == coin
                and (trade.entry.signal_time.year, trade.entry.signal_time.month)
                == UNCERTAIN_LIST
                for trade in study.main.result.trades
            )
            rows.append([study.strategy.name, coin.removesuffix("USDT"), str(count)])
    return [
        "## December 2023 list: DOT or SUI",
        "",
        "Archive and API volumes differ on a few days. Using API volume would swap DOT and "
        "SUI at the bottom of the December 2023 list. This was found before any backtest, and "
        "the saved list was kept because it follows the approved rule. The table shows main "
        "trades in these coins that month. A coin that isn't on the saved list always has "
        "none, so this doesn't show the trades it could have had.",
        "",
        *table(["Strategy", "Coin", "Trades"], rows),
    ]


def _excluded(excluded: Excluded) -> list[str]:
    rows = sorted(
        (time, market_id) for market_id, times in excluded.items() for time in times
    )
    return [
        "## Excluded archive candles",
        "",
        "The archive and the API differ at these times, and it isn't always clear which is "
        "right. They count as missing for every timeframe and aren't replaced. If at least 5 "
        "coins differ at the same time, that time is excluded for every coin. The rule was set "
        "before any backtest. 15 inactive coins couldn't be compared, so faults that affect "
        "only them, or that are in both sources, could remain. The always-included coins use "
        "API candles, so this doesn't apply to them.",
        "",
        *table(
            ["Candle opens (UTC)", "Coin"],
            [
                [f"{time:%Y-%m-%d %H:%M}", "every coin" if coin == EVERY_COIN else coin]
                for time, coin in rows
            ],
        ),
    ]


def _warnings(
    data: Dataset, studies: Sequence[StrategyStudy], excluded: Excluded
) -> list[str]:
    everywhere = len(excluded.get(EVERY_COIN, ()))
    single = sum(len(times) for coin, times in excluded.items() if coin != EVERY_COIN)
    found = [
        f"**Some archive candles are unreliable.** {everywhere} times are excluded for every "
        f"coin, and {single} more candles for single coins. They count as missing. The full "
        "list is near the end.",
        "**Slippage isn't calibrated,** because there's no order-book data. Today's fees "
        "(0.05% taker) are applied to every year.",
    ]
    gaps = sorted(name for name, market in data.markets.items() if market.funding_gaps)
    if gaps:
        names = ", ".join(name.removesuffix("USDT") for name in gaps)
        found.append(
            f"**Funding gaps aren't filled.** They affect these coins: {names}. A trade held "
            "during a gap pays a cautious extra cost and is flagged."
        )
    if any(study.random and study.random.unmatched for study in studies):
        found.append(
            "**Some random simulations couldn't match the number of trades.** The random "
            "entries table shows how many."
        )
    return found
