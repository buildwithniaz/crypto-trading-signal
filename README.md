<p align="center">
  <img src="docs/images/banner.svg" alt="Crypto Trading Signal: signal research, tested honestly. Research only, no live trading." width="100%">
</p>

<p align="center">
  <a href="https://github.com/buildwithniaz/crypto-trading-signal/actions/workflows/ci.yml"><img src="https://github.com/buildwithniaz/crypto-trading-signal/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI test status"></a>
  <a href=".python-version"><img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2ea44f" alt="MIT license"></a>
</p>

# Crypto Trading Signal

**A 24/7 crypto signal analyst for Telegram, plus a strict testing lab that checks
every strategy against real costs and random entries before anyone trusts it.**

- 📡 **Live signals around the clock:** ICT setups every hour and SuperTrend trend
  signals every 4 hours on Binance USDT perpetuals, with charts, follow-ups and
  results tracked automatically.
- 🔬 **Tested the hard way:** over 10 strategy families, walk-forward tests on 2020-2025
  data, fees, slippage and funding included, and every result compared with random
  entries.
- 📈 **Closest to an edge so far: SuperTrend flip.** On 2024-2025 data it never saw
  during tuning, it made **+0.05R per trade over 692 trades** and **beat random
  entries in 20 of 20 runs**. It's now being tracked live.

> [!NOTE]
> **Signals are for watching and learning, not trading advice.** Our pass bar is
> strict, and no strategy has cleared all of it yet. SuperTrend came within reach
> (profit factor 1.097 against a 1.10 bar). Live tracking will show whether its
> small edge holds. The bot never places orders and needs no exchange API keys.

**Contents:** [What's inside](#whats-inside) · [Signal Analyst](#signal-analyst) ·
[Results so far](#results-so-far) · [How it works](#how-it-works) ·
[Method](#how-the-research-works) · [Quickstart](#quickstart) ·
[Claude Code](#built-with-claude-code) · [Roadmap](#roadmap) · [FAQ](#faq) ·
[Contributing](#contributing) · [Disclaimer](#disclaimer)

## What's inside

| Part | What it does | Status |
|---|---|---|
| **Research framework** (`signalbot` CLI) | Collects candles, funding and open interest into TimescaleDB, then runs walk-forward backtests with costs, random-entry baselines and strict pass rules | Done |
| **Signal Analyst** (`signalbot.ict`) | Scans Binance USDT perpetuals around the clock and sends signals to Telegram: ICT setups every hour and SuperTrend (watch-only) every 4 hours. Tracks every signal's result | **Running live**, results tracked |
| **Telegram observation bot** (`signalbot.bot`) | Sent the round 2 strategies (H3, H3-fast, T6) as "observe only" signals, with a Claude news review that could veto them | Switched off on 20 Dec 2026 (3 closed trades, all losses) |

## Features

- **Data collection:** candles, funding and open interest (OI) from public
  endpoints, saved in TimescaleDB. It can resume downloads, find gaps and check
  whether data is fresh.
- **Point-in-time features:** 15m, 30m, 1h and 4h data, with each value used only
  once it's known.
- **Backtester:** fees, slippage, funding, position limits, missing candles and
  trading halts.
- **Research tools:** walk-forward tests, random-entry and buy-and-hold baselines,
  strict promotion rules, a hash-chained trial log, and Markdown reports with charts.
- **Live Signal Analyst:** Telegram signals with charts, follow-up messages for
  entries, targets and stops, results in R after costs, daily and weekly reports,
  session pre-alerts, a news block, and a recovery report after downtime.
- **Tests:** about 1,900 unit and database tests, including look-ahead checks.

## Signal Analyst

A single Python program (`uv run python -m signalbot.ict`) that runs 24/7. It only
reads **public** Binance futures data through [ccxt](https://github.com/ccxt/ccxt),
so it can't trade. It keeps its own records in a small SQLite file
(`data/ict/ict.sqlite`) and needs only `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`
in `.env`.

It sends two separate signal types. Each type has its own label, limits and reports,
and their numbers are never mixed:

**1. ICT setups: "🧪 UNTESTED ICT SETUP"**
- **When:** after every 1-hour close, on the top 50 coins by volume plus BTC and ETH.
- **Rules:** the 4H trend sets the direction. Then it needs a liquidity sweep, a
  market structure shift (MSS) and a fair value gap (FVG) on 1H. Entry is a limit
  order in the FVG, with up to 3 targets.
- **Filters:** a high-impact USD news block, BTC moving hard against the trade,
  crowded funding, one signal per coin, and at most 3 open signals per direction.
- **Tracking:** fill, cancel, targets, stop and time exit on 1-minute candles. Results
  are in R after 0.14% round-trip costs.
- An extra info-only reply lists confirmations from other timeframes and data. These
  never choose a signal.

**2. SuperTrend: "📈 SUPERTREND — WATCH ONLY"** (added 21 Dec 2026)
- **When:** after every 4-hour close, on the top 20 coins.
- **Rules:** SuperTrend(7, 4) flips. Long only above EMA 200 with MACD momentum
  rising, short the mirror. Market entry, stop 3 × ATR(14) reset after each 4H close.
  It exits on the stop or when SuperTrend flips the other way.
- **Why watch-only:** in a walk-forward test it came closest of everything tested,
  but it **did not pass**. See [results](#results-so-far).
- At most 3 open signals per direction are sent. Extra ones are tracked silently, so
  the full result can still be compared with the backtest.
- **Judging:** after 100 closed trades or on 30 June 2027. It stays only if the
  average result is above 0R and the profit factor is at least 1.10.
  Plan: [docs/supertrend-watch-plan.md](docs/supertrend-watch-plan.md).

On Windows, `scripts\start_ict.ps1` starts it in its own window and restarts it if it
crashes. To stop it, write any text to `data\ict\STOP` (`scripts\stop_ict.ps1` does
this).

## Results so far

**R** is a trade's result compared with the risk planned before entry: -1R means
losing that amount. All results are averages per trade, after costs. The pass bar is
deliberately strict (profit factor, enough trades, consistency over time, beating random
entries, and a luck check), because most strategies that look good once don't last.

### Closest to an edge

| Strategy | Unseen test data | Trades | Avg R | Profit factor | Beat random entries | What's missing |
|---|---|---:|---:|---:|---|---|
| **SuperTrend flip** (7, 4, EMA 200) | 2024-2025 | 692 | **+0.05** | **1.10** | **20 of 20 runs** | More proof: 2 of 4 half-years were positive, and a 24% chance it's luck. Now tracked live |
| Donchian breakout | 2020-2025 | 2,063 | +0.04 | 1.09 | 2 of 20 | Shorts made money (+0.08R), longs didn't |
| ICT V2 (strict MSS/FVG) | 2023-2025 | 124 | +0.33 | 1.62 | 20 of 20 | Didn't repeat on 2020-2022 (-0.02R) |

The SuperTrend result holds across settings: on the unseen years, 62 of its 72 settings
were positive. That points to a real but small trend-following effect, not one lucky
setting.

### Everything tested

| Test | Data | Trades | Avg R | Profit factor | Verdict |
|---|---|---:|---:|---:|---|
| Round 1: 5 strategies (A, B, C) | 2023-09 to 2026-09, walk-forward | 485 | -0.10 to -0.30 | 0.62-0.86 | All rejected |
| Round 2: H1, H2a, H2b, H3 | 2023-09 to 2026-09, walk-forward | see reports | - | - | All rejected |
| ICT, live rules (1H) | 2023-2025 | 1,403 | -0.17 | 0.76 | Not passed (worse than random) |
| ICT, same rules | 2020-2022 (fresh data) | 343 | -0.07 | - | Not passed |
| ICT V2 (best of 6 versions) | 2023-2025 | 124 | +0.33 | 1.62 | Didn't repeat on 2020-2022 (-0.02R) |
| Supply/demand zones (3 versions) | 2023-2025 | about 1,000 each | -0.12 to -0.25 | - | Not passed |
| SMC zone playbook | 2023-2025 | 34 | -0.29 | 0.62 | Not passed, removed from the live bot |
| Funding-rate reversal (2 versions) | 2020-2025 | 1,126-1,971 | -0.01 to -0.04 | 0.97 (first) | Not passed |
| Momentum (T6 rules) | 2020-2025 | 1,540 | -0.00 | 0.99 | Not passed |
| Donchian breakout | 2020-2025 | 2,063 | +0.04 | 1.09 | Short of the bar |
| **SuperTrend flip** (tuned on 2020-2023) | **2024-2025, unseen** | **692** | **+0.05** | **1.10** | **Just short of the bar.** Now live, watch-only |

**Live Signal Analyst results** (ICT, since 12 Dec 2026): 13 closed trades, -0.60R
average. That's far too few to judge yet. SuperTrend's live record started on
21 Dec 2026. The bot reports both every day and every week, kept separate.

> [!NOTE]
> The ICT, zone, funding, momentum, breakout and SuperTrend tests used separate
> scripts and downloaded Binance archive data that aren't in this repo. Each had a
> written plan with a pass mark, locked (SHA-256) before any result. Data from
> January to August 2026 was kept back and has not been used for any of them.

## How it works

```mermaid
flowchart TB
    subgraph Data
        API[Public exchange APIs] --> COL[Collector]
        ARC[Binance public archive] --> COL
        COL --> DB[(PostgreSQL +<br/>TimescaleDB)]
    end

    DB -->|research login| MD[Point-in-time readers<br/>and holdout guard]
    MD --> FE[Features and regime filter]
    FE --> SET[Setups]

    subgraph Research
        SET --> BT[Backtester<br/>fees, slippage, funding]
        BT --> WF[Walk-forward tests<br/>and baselines]
        WF --> LOG[Hash-chained trial log]
        WF --> REP[Reports and<br/>promotion rules]
    end

    subgraph Live["Signal Analyst (24/7)"]
        PUB[Public Binance data] --> ICT[ICT setups<br/>every 1H]
        PUB --> ST[SuperTrend<br/>every 4H, watch-only]
        ICT --> TG[Telegram signals<br/>and updates]
        ST --> TG
        TG --> TR[Result tracking<br/>and reports]
    end
```

## Round 1 results (details)

The walk-forward test ran from 1 September 2023 to 1 September 2026, with 12 test
periods. It used monthly watchlists of Binance USDT perpetuals. **R** is a trade's
result compared with the risk planned before entry: -1R means losing that amount.
These numbers are averages per trade:

| Strategy | Test trades | Gross R | Costs R | **Net R** | Profit factor | Decision |
|---|---:|---:|---:|---:|---:|---|
| A-1h (trend pullback) | 0 | no trades | no trades | **no trades** | - | Rejected |
| B-30m (range breakout) | 95 | -0.054 | 0.241 | **-0.295** | 0.62 | Rejected |
| B-1h (range breakout) | 390 | +0.038 | 0.134 | **-0.096** | 0.86 | Rejected |
| C-30m (failed breakout) | 0 | no trades | no trades | **no trades** | - | Rejected |
| C-1h (failed breakout) | 0 | no trades | no trades | **no trades** | - | Rejected |

Costs are slippage, fees and funding, worked out as gross minus net. The gross
results still include some effects of costs. For example, slippage changes the entry
price, and trades with high expected costs are skipped.

### Why there was no edge

- **Costs were too high.** In training, each strategy's costs averaged about
  **0.16-0.20R per trade**. Each strategy's average gross result was only
  **-0.020R to +0.017R**. Of 286 main
  training results, 141 were above 0 before costs, but only 6 were above 0 after them.
- **Costs weren't the only problem.** B-30m lost money **even before costs**.
- **The entries weren't better than random.** B-1h beat only **51.1%** of its
  random-entry simulations, and B-30m beat **20.8%**. Many simulations couldn't
  match the strategy's trade count (797 of 1,000 for B-1h and 635 of 1,000 for
  B-30m), so this comparison is only approximate.
- **A and C never qualified to trade.** A variant needed at least 30 training trades
  and an average above 0 after costs. Otherwise, that strategy didn't trade in that
  test period. Zero trades isn't a 0R result, and it doesn't show how they'd have done.
- **Results were uncertain.** The 95% ranges for both strategies that traded include
  0: -0.61R to +0.04R for B-30m, and -0.27R to +0.09R for B-1h. These results
  **don't prove that the strategies can't work**, but they give no reason to trade them.

Round 1 logged **176 rule variants** across two runs, counting all 88 in each run.
With that many, some can look good by luck.

**B-1h equity after costs.** It's flat when no variant qualified to trade:

![B-1h walk-forward equity and drawdown: $10,000 falls to $8,146, with no trades in most test periods](docs/images/b-1h-walk-forward.png)

<details>
<summary>Show the B-30m chart</summary>

![B-30m walk-forward equity and drawdown after costs](docs/images/b-30m-walk-forward.png)

</details>

### Buy-and-hold comparison

These baselines cover the same dates, include costs and funding, and don't use leverage:

| Baseline | Total return | Max drawdown |
|---|---:|---:|
| BTC | +142.5% | 54.6% |
| Each month's watchlist, equal amounts | -25.4% | 82.4% |

**BTC was chosen with hindsight**, as a market that survived. These baselines are
also invested much more of the time than the strategies, so they don't carry the
same risk.

### Mistakes we found

- **The first full run was invalid.** A bug treated a 50% safety limit as real
  slippage after missing candles, and one buy-and-hold calculation failed. Both bugs
  were fixed, and everything was run again. All 88 rule variants were counted again,
  because the fixes were made after seeing the first run's results.
- **Run 2's buy-and-hold results were also invalid**, because funding could create
  leverage. Only buy-and-hold was fixed and rerun. The strategies don't use that code.

Every run stays in the log, and invalid results are clearly marked.

### Full reports

- [Development report](docs/phase-2-development-report.md) (run 2). **Its
  buy-and-hold table is invalid**, so use the corrected report below.
- [Corrected buy-and-hold report](docs/phase-2-buy-and-hold-report.md)
- [Invalid first run](docs/phase-2-development-report-run1-invalid.md), kept as a record
- [Trial log](docs/phase-2-trials.jsonl) and
  [training scores](docs/phase-2-development-report-training-scores.csv)
- [Data-quality report](docs/data-quality-2026-11-29.md),
  [past watchlists](docs/phase-2-checkpoint-watchlists.md),
  [research plan](docs/phase-2-plan.md) and
  [progress notes](docs/phase-2-progress.md)

> [!NOTE]
> The development reports call the holdout "still unused", which is too broad. They
> haven't been edited, so use the [wording below](#the-locked-holdout) instead. They
> also use old commit hashes. The [commit map](docs/commit-map.md) lists the new ones.

## How the research works

**No look-ahead.** Decisions use only closed candles and data known at that time.
Tests change, remove or cut off later data, then check that earlier results are
exactly the same. They also check that deliberately cheating features are caught.

**Open interest checks.** Archive readings are used only on days that pass checks of
their times. Known bad days are excluded, and a separate check looks for suspicious
values. Only readings **at least 15 minutes old** can be used. Research code can't
read the raw archive, because its database login doesn't have permission.

**Less survivorship bias.** Each monthly watchlist is rebuilt using only earlier
trading volume, and includes coins that later faded or were delisted. **Some bias can
remain.** For example, contract types come from today's records and a few manual
decisions. The results also cover only one exchange.

**Walk-forward testing.** For each 3-month test period, variants are chosen using
only the previous 6 months. New trades stop before each period ends, so every trade
can finish in time.

**Baselines.** Random entries use similar coins, directions, market conditions, exits
and costs. This helps show whether the entry rules add anything. Buy-and-hold shows
how the market did.

**Realistic costs.** Costs include fees, funding, and slippage based on volatility
and volume. Extra tests use 2x and 3x slippage and enter 15 minutes late. **The
slippage isn't calibrated**, because there's no order-book data, and today's fees are
used for every year.

**Hash-chained trial log.** Every real-data backtest is logged before it starts, so
failed runs stay on record. Each line includes a hash of the line before it, so
changes to earlier entries can be detected. **The chain alone can't show whether
the last lines were removed or the whole file was replaced.** Git history helps with
that, so the log is committed after every run. The first 40 commits were rewritten to
remove personal details, so [old hashes can't be fully verified](docs/commit-map.md).

**Strict promotion rules.** A strategy must pass every test. Some of the rules are:
expectancy above 0 after costs, profit factor of at least 1.2, at least 100 trades, at
least 7 of 12 positive test periods, and beating the 95th percentile of random
entries. Win rate alone never decides.

### The locked holdout

The holdout covers 1 September to 29 November 2026. **No strategy backtests have been
run on the holdout. Some data from those dates was used for data-quality checks and
early watchlist work.** That means it isn't completely unseen data.

"Locked" means the research code refuses those dates. The market data itself is
public, so this can't stop someone from using it separately. Because no strategy
passed the earlier tests, the holdout stays locked.

### What data is included

**This repo doesn't include raw exchange datasets.** One test has 9 rounded open
interest readings. The reports include summaries calculated from market data, and a
config file lists the times of candles that must be left out. You download the market
data yourself.

## Quickstart

You'll need [Git](https://git-scm.com/downloads),
[uv](https://docs.astral.sh/uv/getting-started/installation/) and
[Docker](https://docs.docker.com/get-started/get-docker/). uv can install Python 3.12
for you. **You don't need exchange keys.**

Binance isn't available everywhere. Check its terms and your local rules first.

### Windows 11 (PowerShell)

Install [Docker Desktop with WSL 2](https://docs.docker.com/desktop/setup/install/windows-install/)
and make sure it's running. Then download the project and create your `.env` file:

```powershell
git clone https://github.com/buildwithniaz/crypto-trading-signal.git
cd crypto-trading-signal
Copy-Item .env.example .env
notepad .env
```

Set `POSTGRES_PASSWORD` to a long password with **only letters and numbers**, then
save the file. You can leave the other empty settings as they are.

Start the database, then create its tables and the research login:

```powershell
docker compose up -d --wait
uv sync --locked
uv run alembic upgrade head
uv run python scripts/create_research_user.py
```

> **Already use port 5432?** Before you start the database, change **both**
> `POSTGRES_PORT` and `RESEARCH_DB_PORT` in `.env` to the same new port. The
> research login uses its own settings. **Only run one copy of this project at a time.** Every copy uses the same
> Docker project name, so they'd share one database.

Choose the watchlist, then download some recent data:

```powershell
uv run signalbot universe refresh
uv run signalbot backfill --days 110
uv run signalbot status
```

The first backfill can take a while. It's safe to run again if it stops. Without
`--days`, it downloads 2 years. The scanner needs about 100 days of 15m candles, and
newer coins may not have enough. In our Windows test, 110 days took about 7 minutes,
but yours may take longer.

- **`partial`** means some data couldn't be downloaded, for example because the
  exchange was busy. Run the same backfill command again.
- **`NOT COMBINABLE`** open interest is normal in a new database, because its archive
  readings haven't been checked yet. Missing open interest doesn't stop the scanner.
- `status` ends with exit code 1 if anything is stale or can't be combined. That
  doesn't always mean something is broken.

Keep the data up to date with the collector. Leave it running, and press Ctrl+C to
stop it:

```powershell
uv run signalbot run
```

Once the data is up to date, open a second terminal in the project folder and run a
scan:

```powershell
uv run signalbot scan
```

**No setups is a normal result.** Stale candles or funding also mean no signal. Any
setups you see are research candidates from rejected strategies, **not trade
recommendations**.

Run the tests with the database on. They use a separate temporary database:

```powershell
uv run pytest
```

No tests should be skipped, and the full suite can take 15 minutes or more. The 3
live exchange tests don't run unless you use `-m live`.

When you're finished, `docker compose down` stops the database and keeps its data.
**Adding `-v` permanently deletes all your collected data.**

### macOS and Linux

Use the same commands, except for creating and editing `.env`:

```bash
cp .env.example .env
nano .env
```

Use Docker Desktop on macOS. On Linux, use Docker Desktop, or Docker Engine with the
Compose plugin. **This quickstart hasn't been tested on macOS or Linux.** CI runs
the unit and database tests on Ubuntu, but not the live data steps.

### Rerunning the research

`signalbot develop` and `signalbot buy-and-hold` **aren't part of the quickstart**.
They need a lot of historical data, add permanent entries to the trial log and replace
the published reports. Read [CONTRIBUTING.md](CONTRIBUTING.md) first.

### CI

On every pull request and every push to `main`, GitHub Actions runs the unit and
database tests with a temporary TimescaleDB database. **CI fails if any selected test
is skipped.** Live exchange tests don't run in CI.

## Built with Claude Code

This project was built with [Claude Code](https://code.claude.com/docs). Its rules
are in [CLAUDE.md](CLAUDE.md), including closed candles only, no real orders, and
backtests that include costs. Claude Code reads that file automatically. Other rules
are enforced by code and tests.

[.mcp.json](.mcp.json) sets up three MCP servers, which give Claude Code extra tools:

| Server | Used for | Safety |
|---|---|---|
| **Context7** | Current library docs | Searches go to an outside service, so don't include secrets or private details |
| **CCXT** | Public market data only | No exchange keys are included, and CCXT's 10 tools that can make changes are blocked in Claude Code |
| **PostgreSQL** | Checking collected data | It uses a read-only login and never gets the owner's password |

> [!WARNING]
> **The CCXT server does include order, transfer and withdrawal tools.** This project
> only uses its public data. [.claude/settings.json](.claude/settings.json) blocks its
> 10 tools that can make changes, but **that block only works in Claude Code**. Never
> give the server exchange keys.

To continue development with Claude Code:

1. Finish the quickstart. CCXT and Context7 also need
   [Node.js](https://nodejs.org/), because they start with `npx`.
2. To use PostgreSQL, create its read-only login:
   `uv run python scripts/create_readonly_user.py`
3. Run `claude` in the project folder. Review the MCP servers before you approve them.
4. Start with a prompt like this: *"Read CLAUDE.md and docs/phase-2-progress.md, then
   make a plan for [your task]. Wait for my approval before changing anything."*
5. Check the changes yourself, and run the tests. **Don't let an agent open the
   holdout, edit the trial log or place orders.**

## Roadmap

| Phase | Status |
|---|---|
| 1. Data collection and database | **Done** |
| 2. Scanner and backtester | **Done:** rounds 1 and 2 complete |
| 3. News and event research, with LLM review | Built for the observation bot (Claude veto), now switched off |
| 4. Telegram alerts, updates and audit log | **Done:** Signal Analyst running live |
| 5. Custom MCP server and scheduled Claude Code reviews | Partly: read-only PostgreSQL MCP |
| 6. Paper trading for 4-8 weeks, with a dashboard | Live watch-only tracking now. Real paper trading only for a strategy that passes every test |
| 7. Controlled release (signals only) | Not until a strategy passes |

**Next:** let SuperTrend collect 100 live trades, then judge it by the rule fixed in
advance. Every new idea adds to the variants already tested, making it harder to tell
a real edge from luck, so new ideas need a written plan first.

## FAQ

**Will this make me money?**
Nothing here is proven to. SuperTrend came closest in testing, with a small positive
edge on unseen data, and its live record will show whether that holds. Treat the
signals as ideas to check, not instructions.

**Can it trade for me?**
No. It doesn't place orders, and doesn't need exchange keys.

**Why send live signals if nothing passed?**
Live data is the only data that can't have been used in testing. Tracking signals
openly, with costs, is a fair way to check them. Each message says it's watch-only.

**Why publish results that didn't pass?**
Because only showing good results is misleading. The data checks, backtester and
testing process can also be useful for other research.

**Why not adjust the rules until they work?**
Testing enough variants will eventually find one that looks good by luck. Every
variant is logged, and rules aren't loosened after seeing results.

**Why did the scanner find nothing?**
There may be no setup, or the data may be stale or too short. The scanner prints why
it skipped a coin. "No trade" is a valid result.

**Can I use another exchange?**
The collector can use Bybit or OKX with `--exchange`. Their data is stored separately.
**The research results only cover Binance**, and the published backtests can't be
rerun with other exchanges without more work.

**Can I get exactly the same results?**
You can check the code's rule fingerprints and the log's chain. Recreating every
number also needs the same historical data, which isn't included. Public archives can
change.

## Contributing

Bug reports, tests, docs and research ideas are welcome. **Please open an issue before
testing a new strategy.** Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md), and report security problems
[privately](SECURITY.md).

## License

[MIT](LICENSE) © 2026 buildwithniaz. The license covers this project's code and docs,
not market data from exchanges or other services.

## Disclaimer

**This project is for education and research only. It isn't financial, investment,
legal or tax advice, and nothing here is a recommendation to buy or sell.**

- **Trading crypto is risky.** With leveraged products such as perpetual futures, you
  can quickly lose all the money you put in, and possibly more.
- **Past or simulated results don't predict future results.** Backtests can be wrong,
  and real costs can be higher.
- **The software may have bugs, and its data may be wrong, late or missing.** It comes
  with no warranty. You're responsible for how you use it.
- **You must follow Binance's terms of use**, including its data terms, the terms of
  any other service you use, and your local laws. **This repo doesn't redistribute raw
  exchange datasets**; see [what data is included](#what-data-is-included).
- This project isn't affiliated with or endorsed by Binance, Anthropic or any other
  company mentioned here. Their names belong to their owners.
