<p align="center">
  <img src="docs/images/banner.svg" alt="Crypto Trading Signal: signal research, tested honestly. Research only, no live trading." width="100%">
</p>

<p align="center">
  <a href="https://github.com/buildwithniaz/crypto-trading-signal/actions/workflows/ci.yml"><img src="https://github.com/buildwithniaz/crypto-trading-signal/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI test status"></a>
  <a href=".python-version"><img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2ea44f" alt="MIT license"></a>
</p>

# Crypto Trading Signal

**An open-source framework for collecting crypto market data, finding trade setups,
and checking honestly whether they'd work after costs.**

> [!IMPORTANT]
> **This is a research framework, not a profit bot.** Round 1 tested 5 strategies
> with strict walk-forward validation, and **found no edge after costs**. All five
> were rejected. Only two made any test trades, and both lost money after costs.
> [See the results](#round-1-results).
>
> It never places orders and doesn't need exchange API keys. Telegram alerts and
> LLM review aren't built yet.

**Contents:** [Features](#features) · [How it works](#how-it-works) ·
[Results](#round-1-results) · [Method](#how-the-research-works) ·
[Quickstart](#quickstart) · [Claude Code](#built-with-claude-code) ·
[Roadmap](#roadmap) · [FAQ](#faq) · [Contributing](#contributing) ·
[Disclaimer](#disclaimer)

## Features

- **Data collection:** candles, funding and open interest (OI) from public
  endpoints, saved in TimescaleDB. It can resume downloads, find gaps and check
  whether data is fresh.
- **Point-in-time features:** 15m, 30m, 1h and 4h data, with each value used only
  once it's known.
- **Three setup types:** trend pullback (A), range breakout (B) and failed breakout
  (C), as 5 strategies with 22 base variants.
- **Market regime filter:** trend, range and chaos. By default, it blocks altcoin
  longs while BTC is in a downtrend.
- **Backtester:** fees, slippage, funding, position limits, missing candles and
  trading halts.
- **Scanner:** `signalbot scan` uses the same signal code as the backtester and
  prints setups with their data times and sources. It sends nothing.
- **Research tools:** walk-forward tests, random-entry and buy-and-hold baselines,
  strict promotion rules, a trial log, and Markdown reports with charts.
- **Tests:** over 1,200 unit and database tests, including look-ahead checks.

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
    FE --> SET[Setups A, B and C]

    subgraph Research
        SET --> BT[Backtester<br/>fees, slippage, funding]
        BT --> WF[Walk-forward tests<br/>and baselines]
        WF --> LOG[Hash-chained trial log]
        WF --> REP[Reports and<br/>promotion rules]
    end

    subgraph Live
        SET --> SC[Scanner<br/>prints to terminal]
        SC -.-> LLM[LLM review<br/>planned]
        LLM -.-> TG[Telegram alerts<br/>planned]
        TG -.-> OUT[Outcome tracking<br/>planned]
    end

    classDef planned stroke-dasharray: 5 5
    class LLM,TG,OUT planned
```

Dashed parts aren't built yet. The scanner's setups are only candidates: none of
these strategies has been approved.

## Round 1 results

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
| 2. Scanner and backtester | **Round 1 done:** no edge found |
| 3. News and event research, with LLM review | Planned |
| 4. Telegram alerts, updates and audit log | Planned |
| 5. Custom MCP server and scheduled Claude Code reviews | Planned |
| 6. Paper trading for 4-8 weeks, with a dashboard | Planned, and only for a strategy that passes every earlier test |
| 7. Controlled release (signals only) | Planned |

**Round 2 ideas.** None has been approved or tested:

- Look for setups with bigger moves, so costs take up less of each result.
- Collect order-book data to calibrate slippage.
- Use better-matched random entries, and choose the method before seeing results.
- Test fewer ideas, with the rules written down first.
- Add new data as time passes, instead of reusing the same test period.

Every new idea adds to the 176 variants already tested, making it harder to tell a
real edge from luck.

## FAQ

**Will this make me money?**
There's no evidence that it will. Every strategy in round 1 was rejected.

**Can it trade for me?**
No. It doesn't place orders, and doesn't need exchange keys.

**Why publish a failed result?**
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
