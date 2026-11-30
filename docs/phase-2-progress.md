# Phase 2 progress

Read this first when resuming, then the approved plan in
[phase-2-plan.md](phase-2-plan.md). The branch is `feat/phase-2-scanner-backtester`.

## Rules that are easy to miss

- **Ask before opening the holdout** (2026-09-01 to 2026-11-29). **It isn't
  approved.** The user approved the 15m and funding download only for dates
  before it. Don't add holdout data to the database.
- Real backtests only through `signalbot develop`. It needs committed code, and
  logs every run in `phase-2-trials.jsonl`. Commit that log after every run,
  including failed ones. **Any change to the rule code or settings counts as
  new variants.**
- After each step, run `uv run pytest` with the database running. Database tests
  must not be skipped. Then update this file and commit.

## Status

| Step | Status |
|---|---|
| 0. Branch, approval and starting tests | Done: 291 tests passed, 0 skipped (3 opt-in live tests not run) |
| 1. OI access, live check and enforcement tests | Done (details below) |
| 2. Features, readers, holdout guard and look-ahead tests | Done (details below) |
| 3. Regime filter | Done (details below) |
| 4. Setup A, end to end | Done (details below) |
| 5. Backtester and costs | Done (details below) |
| 6. Metrics, trial log and report, including trades per week | Done (details below) |
| 7. Setups B and C | Done (details below) |
| 8. Past watchlists: daily data, **checkpoint**, then 15m data | Done (details below) |
| 9. Walk-forward, baselines and development report | **Fix and rerun approved, not started.** The first run is invalid. Start at "NEXT: fix both bugs and rerun step 9" |
| 10. Review, then the holdout if approved | Not started |

## Step notes

### Step 1: OI access (30 November 2026)

**Built**
- **Database:** migration 0005 adds the view `research.usable_open_interest`. It
  has 30m API and verified archive readings only, without excluded or unclear days.
- **Login:** `signalbot_research` can read only the tables in `RESEARCH_RELATIONS`
  (`db/readonly.py`), not the original OI table or its storage chunks. To create or
  reset it, run `uv run python scripts/create_research_user.py`. Both are set up in
  the real database, and the password is in `.env`.
- **`marketdata/oi.py`:** the only OI reader. It refuses logins that can read the
  original OI table. `as_of(symbol, t)` enforces `t - 15 min` and the 60-minute age
  limit. API readings can be used alone only after 48 matches and no mismatches,
  judged in time order so later data can't change earlier results.
- **`marketdata/oi_check.py`:** the live check. Its limits are constants at the top.
- **`marketdata/candles.py`:** loads only closed candles, indexed by **open** time.
- **MCP:** the launcher now also blocks `RESEARCH_*` variables.

**Checked**
- `tests/unit/test_research_boundaries.py` limits imports and SQL in all research
  packages, including new ones. Step 2's holdout guard can extend it.
- Putting back a bug found during review (a bad price could hide an earlier
  jump) made its test fail, as it should.
- **Real data before 2026-09-01, with no returns calculated:** OI was blocked for
  0.58% of results, mostly during each coin's 2-day warm-up. Several coins jumped
  together at three times: 2025-02-03 02:30, 2025-10-10 21:30 (the real crash) and
  2026-08-22 05:30 UTC. The limits weren't changed after seeing this.

### Step 2: features and holdout guard (30 November 2026)

**Built**
- **`marketdata/scope.py`:** every reader needs a `DataScope`. `development_scope()`
  stops at 2026-09-01 00:00 UTC. **There's no way to open the holdout yet.** Step 10
  adds it after approval.
- **`marketdata/funding.py`:** loads exact settlement times and recorded gaps.
- **`features/`:** `compute_features(CoinData)` returns one table per timeframe
  (15m, 30m, 1h and 4h). **Every row is indexed by when it became known**, which is
  its close time. All timeframes come from 15m candles, and 4h is built from 1h.
  A missing bar is a row of NaN. Use `latest_known` to join timeframes.
- **`features/library.py`:** every feature is registered in `FEATURES`. A test fails
  if a calculation isn't used by a registered feature.
- **Funding rules:** settlements have a 1-minute lag. Funding is unavailable once a
  settlement is over 5 minutes overdue, or if its interval crosses a recorded gap.
- **`OpenInterestHistory.changes`:** a fast version of `as_of(t).change(period)`. A
  test checks that they match exactly.

**Checked**
- **Look-ahead tests** (`tests/unit/lookahead.py`): later candles, funding and OI are
  changed, removed or cut off, then the results must match exactly. Use
  `find_lookahead` for regimes and setups too. It catches all seven features that
  were written to cheat.
- **Import rules:** only `marketdata` can use the database, only `scanner` can use
  `live_scope`, and only `marketdata` can use `DataScope` directly.
- **Real data before the holdout (BTC, TAO and EVAA), with no returns calculated:**
  about 0.4 seconds per coin. TAO funding is unavailable from 04:15 to 12:00 UTC
  around the June gap, as intended.

### Step 3: regime filter (30 November 2026)

**Built**
- **`regime/classifier.py`:** `classify(coin_4h, btc_4h, times, ...)` gives `regime`,
  `btc_regime` and `longs_blocked` for each time, using the latest completed 4h bar.
  A missing 4h bar means unknown. An older regime is never used instead.
- **Order:** unknown, chaos, trends, then range. BTC being unknown or in chaos
  applies to every coin. Otherwise, each coin keeps its own regime.
- **Volatility limit:** at least 513 of the previous 540 4h bars must have data
  (the plan didn't set a minimum).
- **Setting:** `[regime] block_alt_longs_in_btc_downtrend`, on by default.

**Checked**
- Every limit, the order of the rules, the exact time a regime changes, and
  look-ahead using both coins' data.
- **Real data before the holdout, with no returns calculated.** The regime is known
  from 2025-03-09 (100 days after the data starts), or 2026-01-11 for EVAA:

| Coin | Chaos | Trend-up | Trend-down | Range |
|---|---|---|---|---|
| BTC | 5.0% | 28.9% | 26.9% | 39.2% |
| ETH | 5.7% | 28.8% | 26.5% | 39.0% |
| SOL | 6.5% | 24.2% | 30.6% | 38.7% |
| TAO | 7.0% | 19.0% | 37.9% | 36.2% |
| EVAA | 14.3% | 10.1% | 46.7% | 29.0% |

### Step 4: Setup A and the scanner (30 November 2026)

**Built**
- **`setups/base.py`:** the scanner and backtester both use
  `find_signals(strategy, variant, SetupInput)`. Signals are indexed by when they
  became known. Rules are written once for longs, and shorts use flipped prices
  (`Side.price`). A long and a short at the same time cancel each other.
- **`setups/pullback.py`:** Setup A. **`setups/library.py`:** `STRATEGIES`, with
  variants in a fixed order. New strategies added there get the look-ahead tests
  and are compared with the scanner automatically.
- **`signalbot scan`:** uses only the research login, then prints setups with data
  times and sources. It sends nothing. Stale candles or funding mean no signal, and
  stale BTC data stops every coin. Blocked or missing OI doesn't stop signals.
- **`marketdata/universe.py`:** the latest watchlist, refused for backtests.

**Details the plan left open for Setup A**, decided before seeing any returns:
- A pullback can start only after a 1h close at least 1 ATR from the anchor. It
  starts with the first touch and ends with the next close that far away.
- The trigger must be one of the four 15m bars **after** the touch becomes known.
- Only an actual signal uses up a pullback. A trigger blocked by the regime or
  stop limits doesn't.
- A missing 1h bar starts the tracking over.

**Checked**
- Every rule and limit, for longs and mirrored shorts.
- Look-ahead tests for all six variants, around real signal times. A signal
  written to cheat was caught.
- Scanner signals exactly match backtester signals, on bars with signals and the
  bars on either side.

### Step 5: backtester and costs (30 November 2026)

**Built**
- **`backtest/market.py`:** `build_market` puts every coin on the same 15m grid. At
  row r, a decision can use row r and earlier, plus the open of row r + 1.
- **`backtest/costs.py`:** `expected_slippage` is for decisions and uses only past
  conditions. `fill_slippage` is for fills and uses the worse of past conditions
  and the fill bar's. The 2x and 3x stress tests change fills only.
- **`backtest/trade.py`:** follows one trade bar by bar, including funding.
- **`backtest/engine.py`:** `run_backtest(signals, markets, config, RunOptions)`
  handles the portfolio. It also supports delayed entry and running without
  portfolio limits. Skipped trades and their reasons are kept.
- **Settings:** `[backtest]` in `config/settings.toml`. A test checks them against
  the approved values.

**Timing and R problems found in review and fixed.** Putting each one back made a
test fail:
- Entries at the same time all use the same equity, because their fills aren't
  known yet.
- A time exit frees its slot straight away, but its result is used one bar later
  (`settled_row`). Its slippage depends on the next bar.
- **R uses the risk planned at the decision**, not the actual fill. Otherwise, a
  bad entry fill would make the loss look smaller.
- The cautious cost for missing funding is charged at the exit. Charging it
  earlier would reveal that the trade stays open.

**Details the plan left open**, decided before seeing any returns:
- A bar without volume can't be used to enter or exit. After 24 hours without
  trading, the position closes at the last traded price with 3x slippage, and
  the result is flagged.
- Targets are never filled at a better price, even if the bar opens past them.
- The cost limit uses two taker fees and twice the expected entry slippage.
- The minimum order is $10. Slippage is limited to 50% of the price.
- Any trade open during part of the June funding gap pays the cautious cost,
  because the exact missing time isn't certain.

**Not done yet:** no returns have been calculated on real data.

### Step 6: metrics, trial log and report (30 November 2026)

**Built**
- **`research/metrics.py`:** every metric in the plan, plus **trades per week** for
  each strategy and overall. Weeks without trades count too. The 95% ranges come
  from resampling whole weeks. `None` means a metric can't be calculated, never zero.
- **`research/trials.py`:** the trial log, which will be `docs/phase-2-trials.jsonl`.
  **Every real-data backtest must run inside `TrialLog.record`.** It saves a line
  before the run starts, so failed runs stay on record. If an earlier line changes,
  the log refuses new runs. Only git history can show whether the last lines were
  removed or the whole file was replaced, so commit the log after every run. Nothing
  has been logged yet, because no real-data backtests have been run.
- **New variants:** changing the strategy, variant, filters, rule code or settings
  counts as a new variant. Entry delay and slippage tests are reruns: record them in
  `details`, and **don't use changed settings for `Trial.settings`**.
- **`research/fingerprint.py` and `version.py`:** identify the exact data, settings
  and code. Any change to the code in `RULE_PACKAGES`, even a comment, counts as new
  rules. **Finish the research code before starting real runs**, or the variant count
  will be too high.
- **`research/report.py` and `charts.py`:** markdown reports with PNG charts. Every
  report must explain its survivorship bias, list its data sources and use one period
  for every strategy. It refuses trades that enter outside that period, because they
  would be in the equity curve but not the tables.
- **New package:** `matplotlib`, used without `pyplot`.

**Details the plan left open**, decided before seeing any returns:
- Profit factor uses each result as a percentage of equity at entry. Otherwise, later
  trades would count more as the account grows.
- A trade that breaks even counts as a loss. With no losing trades, profit factor is
  "undefined".
- Under 30 trades is marked as a small sample.
- A group's drawdown uses only its own trades, sized as in the full run.

**Checked**
- Metrics against hand calculations, and eight ways of changing the trial log.
- A full sample report and chart, created from made-up trades and looked at. The
  gross result minus costs equals the net result.

### Step 7: Setups B and C (30 November 2026)

**Built**
- **`setups/breakout.py`** (B) and **`setups/sweep.py`** (C), on 30m and 1h. With
  Setup A, that's 5 strategies and **22 variants**, as planned. Setup D is left out.
- The scanner, look-ahead tests and scanner comparison include them automatically.

**Details the plan left open**, decided before seeing any returns:
- **B:** the range width, breakout and retest limits use the ATR from the bar
  **before** the breakout. Only one breakout is tracked at a time. If time runs out,
  that same bar can be a new breakout. A missing bar cancels the wait for a retest.
- **C:** a level is unbroken only if price hasn't gone below it at all since the
  swing, even briefly. Depth uses the ATR from before the move. For "within 3
  bars", the first bar below the level counts as the first. Only the latest level
  that's old enough is used. A missing bar clears every level.
- **Both:** a trigger blocked by the regime or stop rules doesn't use up the setup.
  Stops use the ATR at the signal.

**Checked**
- Limits, both directions and both timeframes, with hand-made bars.
- Look-ahead tests for all 22 variants, around real signal times. Each needs at
  least 3 signals, or the test fails. The first made-up market had too few B
  retests, so the test data's volume now varies more. The setup rules and the
  minimum didn't change.
- The scanner comparison now covers at least one signal from every strategy.

### Step 8, part 1: daily data and past watchlists (30 November 2026, local time)

The checkpoint report is
[phase-2-checkpoint-watchlists.md](phase-2-checkpoint-watchlists.md). The user
answered its questions on 30 November 2026 (see part 2).

**Built** (commit `616e58c`; all 1,003 tests passed)
- **`collector/kline_archive.py`:** lists archive files, and downloads and strictly
  checks daily ones. The daily download is resumable, and each file is saved in its
  own transaction. Any error makes the whole download incomplete.
- **`universe/past.py`:** the list rules. **`universe/build.py`:** builds every list
  and lists the 15m files needed, without downloading them.
- **Migration 0006:** `research.archive_files` and `research.daily_candles`, already
  in the real database. The research login can't read them yet.
- **Commands:** `signalbot history download-daily` and `signalbot history checkpoint`.
  There's no 15m download command yet.

**Results**
- **Download complete:** 940 symbols and 20,103 files (34.2 MB), with 600,278 candles
  and no errors. My first count missed 22 contracts: 5 with Chinese names and 17
  `SETTLED` ones. Archive symbols are never merged.
- **Lists:** 45 lists, from March 2023 to November 2026. 112 coins are on at least
  one list, and 92 of them aren't on today's watchlist.
- **Not final:** 17 lists, because five contracts (EOS, MATIC, RNDR, SXP and TOMO)
  aren't in our records. Counting all five as crypto would make it 117 coins.
- **Checks:** all 45 lists match a separate rebuild, and also match when later data
  is removed. These checks use the same daily data and contract types.

**Details the plan left open**
- A break in trading of more than 7 days restarts a coin's listing age.
- A coin must have traded on the day before the list is made.
- Every unclear contract ranked above the last confirmed coin needs a decision.
- Each coin's 15m data covers 4 months before its first list to 1 month after its
  last one. BTC covers every month.

**The user needs to decide:**
1. Are the five unclear contracts crypto? *Recommended: count all five as crypto.*
   The code needs a way to record the user's answers. Don't edit `instruments`.
2. Can the 15m and funding data be downloaded? *Recommended: only data from before
   the holdout.* That's up to 1,852 files of each (234 MB for 15m and 1.9 MB for
   funding), or about 1.8 GB in the database. Leave out the holdout months until the
   user approves opening the holdout.
3. Only before the holdout: where should November 2026 funding come from? It isn't
   in the archive yet.

**After approval:** record the decisions and rebuild the lists. Then build the 15m and
funding import with separate research tables, limited to the approved dates. Compare
shared coins with API data, including funding. Don't fill the 24 June 2026 funding
gap, even if the archive has it. Then start step 9.

### Step 8, part 2: final lists and 15m import (30 November 2026)

**The user's decisions**
- EOS, MATIC, RNDR, SXP and TOMO count as crypto.
- Old and new symbols of the same coin never both count in one list. The one with
  higher volume that month is kept, and any overlap is flagged.
- The 15m and funding download is approved **only for dates before the holdout**.

**Done**
- **Restart:** the database started cleanly, and all 22 recorded counts matched.
- **Lists:** 42 lists (March 2023 to August 2026), with 113 coins, are saved in
  `research.past_watchlists`. **No month has both symbols of a coin.** The rule covers
  MATIC/POL, RNDR/RENDER, TOMO/VIC, EOS/A, FTM/S and MKR/SKY. All 42 match a separate
  rebuild, and stay the same without later data.
- **Holdout:** the new tables reject holdout rows, even from the database owner
  (migration 0007). The four coins that are only on holdout lists weren't
  downloaded. The older daily table still has September and October 2026, but the
  list builder ignores those dates and the research login can't read the table.
- **Download:** 3,638 files (232.2 MB), 5,283,376 candles and 212,544 settlements.
  All checksums match, with no errors or missing 15m bars.
- **PUMP:** 864 early rows were left out. Its data starts at 2025-07-10 07:30, and
  the database rejects anything from before 10 July.
- **Funding:** all 40,838 settlements shared with the API match exactly. 15 coins have
  the 24 June 2026 gap, and it isn't filled.

**Unreliable archive candles.** The 14 January check led to a full comparison:
- **What was compared:** 1,100,001 candles with our saved API data, and the other
  3,642,710 with Binance's public API (in memory only), for the 98 coins Binance
  still lists. **604 candles differ, at 27 times.** 15 inactive coins couldn't be
  compared.
- **Worst case:** on 28 October 2024, from 20:00 to 21:00, the archive has no volume
  for all 44 coins. The 21:00 candle is also mostly missing. The API has normal trading.
  On 10 November 2023, BTC is frozen for five candles. The archive isn't always the
  one that's wrong, so this only shows that the sources disagree.
- **Rule, set before any backtest:** candles that differ count as missing. They're
  never replaced, and stay in the database. If at least 5 coins differ at the same
  time, it's excluded for every coin. `config/excluded_candles.csv` has 19 times for
  every coin and 8 single candles, 824 stored candles in total. Candles are left out
  in `load_history_candles`.
- **December 2023 list:** using API volume would swap DOT and SUI. The saved list was
  kept, because it follows the approved rule. The report counts affected trades.

### Step 9: code (30 November 2026)

**Built**
- **`research/dataset.py`:** prepares one coin at a time. The real data takes about 9
  minutes to prepare, and peaks at 2.5 GB of memory.
- **`research/walkforward.py`:** 12 folds, variant choices, and funding and OI filters.
  No entries in the last 49 hours of a period: 24 for the longest trade, 24 in case
  trading stops, and 1 to spare.
- **`research/baselines.py` and `buyhold.py`:** random entries and buy-and-hold.
- **`research/promotion.py`:** every development rule. The holdout is separate.
- **`research/develop.py`, `dev_report.py` and `run.py`:** run and log every test,
  then write `phase-2-development-report.md`. The command is `signalbot develop`.

**Details the plan left open**, decided before seeing any returns:
- All test folds run as one portfolio, so equity carries over. Each signal uses its
  own fold's target (`target_r`).
- Each filter chooses its own variants. Within each comparison group, every filter
  uses the same coins, folds and starting signals. Groups with OI use only folds
  with OI for all of their training.
- Random entries get up to 6 tries to match the number of trades. The report shows
  how many simulations still don't match.
- A final variant must also qualify in the last 6 months before the holdout.
- The always-included coins use our API data and the main choices, for test periods
  from June 2025.

**Checked**
- Changing or removing test-period data doesn't change any training score or choice.
- A full run on made-up data logs every test before it starts, with all of Setup A's
  24 filtered variants.
- **The backtester is about 2.4x faster,** with identical trades, skipped signals and
  equity in four comparisons. Without this, random entries could take hours for
  each strategy.

### Step 9: first run, INVALID (30 November 2026)

The user has approved the fixes and a rerun (see the next section). The holdout
hasn't been opened.

**What ran**
- `signalbot develop` at commit `d1efd24` ran 378 logged backtests, and all of them
  finished. That's 88 rule variants. `70b951a` has its unchanged report and log.
- One replay of B-1h's main test was logged afterwards, to explain an equity drop.
  It matched the first run exactly: 206 trades and -0.24210R. It used the same rules
  and settings, so it's the 379th run but not a new variant.
- The report says "no edge found", but **that result isn't valid.**

**Bug 1: 50% slippage after missing candles (affects results)**
- After a missing candle, `past_atr` and the next candle's `bar_range` are both
  unknown. `slippage()` then returns its 50% safety limit (`MAX_SLIPPAGE`), as if
  it were real slippage.
- **Example:** a WIF short entered at 16:00 on 28 October 2024. It closed on the first
  candle after the excluded outage (the candle that closes at 21:30) and lost
  **15.8R**: 1.2R from price, 14.6R from slippage and about 0.04R from fees. It's
  B-1h's only trade below -1.5R, and caused a one-candle equity drop of $678.
- **Rough effect on B-1h:** if slippage on that trade were about 0.1R, expectancy would
  be about -0.17R instead of -0.24R. This ignores changes to later position sizes, so
  it's only an estimate.
- **Why this could change the decisions:** a trade closing on the first candle after
  any excluded one can be affected. That includes training and random entries. Some
  training averages are just below zero, such as -0.028R for A-1h `ema20-2.5R` and
  -0.033R for B-1h `immediate-2.5R` in fold 6. A fix could change which variants are
  chosen. **How many trades are affected in training isn't known.**
- **Why tests missed it:** the trading-halt tests kept the conditions known.

**Bug 2: buy-and-hold shows `nan`**
- `_Account.settle` handles every coin's funding, even coins it doesn't hold. Zero
  coins x a missing price gives `nan`. No strategy backtest uses this code.

**Fixes:** approved, but not made yet. See "NEXT: fix both bugs and rerun step 9".

**Checked and fine**
- **Training trades:** main training used 22 variants in 13 windows, with 92-1,216
  trades in each of the 286 results. Only 5 were positive: one for B-30m in fold 2's
  training, and four for B-1h in fold 5's training. **Bug 1 affects these results
  too**, so this only shows that trades weren't blocked.
- **Filters:** the two OI groups' final results are identical, but 190 of their 440
  training scores differ. In the test folds that the filters chose, only 1 of 3,379
  signals has missing data, so identical results are possible.
- **DOT or SUI:** in this invalid run, B-30m made 2 DOT trades in December 2023. No
  other strategy traded either coin that month.

### NEXT: fix both bugs and rerun step 9 (approved 30 November 2026)

**START HERE in a new session.** Nothing in this section has been done yet.

**The user's decision**
- Fix both bugs as proposed and rerun step 9. Count all 88 variants again, for **176
  rule variants in total**. Don't change how they're counted.
- **Don't change any setups, filters, settings or promotion rules.**
- Add a diagnostic section to the new report (part 3).
- **Stop for the user's review before the holdout. The holdout isn't approved.**

**0. Before changing code**
- Start the database with `docker compose up -d --wait`. Check that nothing is
  uncommitted, and that `TrialLog(TRIAL_LOG).counts()` gives 115 variants, 379 runs and
  0 failed, with 88 from `rule_variants`.
- Save fixed SHA-256 hashes of every trade, skipped signal and equity value. Use
  made-up data **without missing candles**, and the code at `d1efd24`. Cover normal,
  delayed, no portfolio limits, and the approved 0.2R cost rule. Don't use Python's
  `hash()`, because it changes each time Python starts.
- Keep the first report as `docs/phase-2-development-report-run1-invalid.md`, with its
  charts in `docs/phase-2-development-report-run1-invalid-charts/`. Update its image
  links and keep its INVALID notice. `signalbot develop` overwrites the original.
  The original, without the notice, is in `70b951a`.

**1. Slippage fix** (`backtest/market.py` and `backtest/costs.py`)
- Only change `fill_slippage`. **Leave `expected_slippage`, `past_atr` and
  `past_volume` as they are.** If conditions are unknown when deciding on an entry,
  it must still be refused.
- **Earlier conditions:** if ATR or volume is unknown just before the fill, use its
  latest known value from **before the fill**. Build these values from the coin's
  whole feature table before limiting it to the backtest's dates, so history from
  before the first date counts too. Never fill backwards.
- **Fill candle's range:** only if its true range is unknown, use the largest of
  `high - low`, `abs(high - last traded close)` and `abs(low - last traded close)`,
  divided by the fill candle's close. That last close must be from before the fill
  candle, including history from before the first date. If there isn't one, use only
  `high - low`. If the true range is known, don't change it.
- Still use the higher ATR/range and the lower volume. Keep the formula, its settings,
  the stress multiplier, the 50% limit and the 3x slippage for halted trades. If a
  condition has never been known, keep the 50% limit.
- Buy-and-hold also uses `fill_slippage`, so it gets this fix too.
- **Tests:**
    - Exits after one missing candle, and after several. Cover longs and shorts,
      stops that were gapped past, and time exits.
    - A case like WIF: a short with five missing candles and an exit on the next one.
      Slippage must match a hand calculation and be nowhere near 50%.
    - Known values from before the backtest's first date, and values that were never
      known (still 50%).
    - Only the ATR, only the volume or only the range is unknown.
    - Entries with unknown conditions are still refused.
    - Later data can't change the fill. Also test that a version that fills backwards
      is caught.
    - Put the old bug back temporarily, and check that the new tests fail.
    - **The hashes from part 0 must match exactly.**

**2. Buy-and-hold fix** (`research/buyhold.py`)
- `_Account.settle` must skip coins that aren't held.
- Refuse any equity, cost or funding value that isn't a finite number.
- **Tests:** a coin that starts trading late and has funding from earlier (this gave
  `nan`), and a check that a non-finite result is refused. Add a late-starting coin
  to the full-report test, because its `nan` check missed this.

**3. Diagnostic section: do costs remove a raw edge?** (requested by the user)
- For each strategy, show **gross R before costs, net R after costs**, and the average
  fees, slippage and funding per trade. Also show the trade count.
  Check that `net = gross - slippage - fees + funding`. Funding can be negative
  (paid) or positive (received), so keep its sign.
- **Test trades:** show the main walk-forward results for each strategy. If a strategy
  has no test trades, show that and don't show zeros.
- **Training trades:** also show these, or strategies without test trades would have
  nothing to show. In the first run, that was A-1h, C-30m and C-1h. For each variant
  and training window, record gross R, slippage, fees and funding with the existing
  net result. Save them in the trial log, from the same backtests, with no extra runs.
  Show each variant separately, then a summary for each strategy.
- **Training windows overlap**, so the same trades can be counted more than once. Show
  averages across windows, the range, and how many windows are positive before and
  after costs. Don't add up trades across windows or show 95% ranges. Label them as
  **training results, not evidence of an edge**.
- **`choose` must keep using only the net result and trade count.** Test that changing
  any diagnostic value never changes a choice. Nothing here can affect a promotion
  rule.
- **Say in the report:** gross R uses the trades that were taken after the approved
  cost rule and position limits. Targets also depend on the actual entry price, which
  includes slippage. So it isn't a separate backtest without costs. A positive gross
  result isn't an edge that can be traded, and 176 variants can look good by luck.
  Don't suggest changes to make a strategy pass.

**4. Show both runs in the new report**
- Add a section that explains both bugs, the fix, when it was made (**after seeing the
  results**), and that it could improve them. Say that all 88 variants were counted
  again. Link to the first report.
- Explain that the header's variant count also includes test procedures, such as
  random entries, so it's higher than the 176 rule variants.
- Compare the runs using the trial log, not numbers typed by hand. `details.commit`
  starting with `d1efd24` is the first run. **Leave out its replay**
  (`details.purpose` starts with "diagnostic replay"). Show changes in:
    - every training score, with a summary of how many changed and the largest changes
    - every chosen variant, including the final ones
    - test results, delayed entry, 2x and 3x slippage, no portfolio limits, random-entry
      thresholds, filter comparisons, and always-included coins
- The log doesn't include promotion decisions, so recalculate any it has enough data
  for. Take the rest from the first report, and say so. Explain every change that the
  fix caused, and say if a cause isn't known. Always show both runs, even if nothing
  changed.
- Small label fix: the random-entry table has two columns called "Strategy". Rename
  the second one to "Strategy expectancy".

**5. Test, commit and run**
1. Finish **all** code and report changes before any real run. Any later change to
   the rule code counts every variant again.
2. Run the full tests (about 8-12 minutes, database running, none skipped). Commit
   only if they pass, and check that `config/excluded_candles.csv` is in Git. Nothing
   can be uncommitted, or the run will refuse to start.
3. Run `uv run signalbot develop` in the background. It should take about 35 minutes.
   Save its own exit code, because a later `tail` command can hide a failure. If it
   fails, keep and commit the log, tell the user, and don't rerun without asking.

**6. Check before reporting any result**
- Every run finished. There are **176 rule variants**, the new run has one commit and
  one settings fingerprint, and the settings fingerprint matches the first run's.
  `data_until` must be 2026-09-01 00:00 UTC. The data, OI and watchlist fingerprints
  must also match (`5fabf7026936`, `9f724dc678e7` and `844a2078fc74`).
- Look for `nan` and sudden equity drops in the report and all five charts. The
  largest trade losses and highest slippage must make sense. **No fill may have
  slippage near 50%** unless its conditions were never known. This needs individual
  trades, so log any replay in the trial log and check that it matches exactly.
- Check how many random simulations didn't match the trade count (635 of 1,000 for
  B-30m and 697 of 1,000 for B-1h in the invalid run). Say how this limits the
  comparison. Don't change the method.
- Gross minus costs equals net in every diagnostic row.
- If there's another bug that could affect results, mark the report invalid, commit
  the evidence, and ask the user before fixing it.
- Update this note and commit it with the report, charts and log. Then **STOP for the
  user's review before the holdout.** Report the result plainly, even if no edge is
  found.

## Open issues

- **Undetected candle faults:** faults in both sources, or only in the 15 coins that
  couldn't be compared, could remain.
- **The collector's own data:** Binance can change old candles. Recheck the saved API
  candles before relying on them for live signals.

- **14 January 2025:** the archive's daily volume is 0.6-1.9% lower than our 15m data
  for all 17 coins compared that day. The cause is unknown. It doesn't change any
  list. **Compare that day's 15m candles before using them.**
- **PUMPUSDT:** it may be two different contracts. **Leave out everything from before
  2025-07-10 when importing 15m data.** Check new coins for the same problem.
- **Coins that stop trading:** files can continue with flat prices and no volume.
  Use actual trading, not whether a file exists.

- **Slow tests:** the signal look-ahead tests take about 4 minutes.

- **The 0.2R cost limit may skip many trades.** Two taker fees alone use 0.2R when
  the stop is 0.5% away, so the stop must be wider than that once slippage is
  added. This is an approved rule, so don't loosen it after seeing results. The
  report will show how many trades it skips.

- **OI loading is slow:** about 25 seconds for all 21 coins. Every load starts from
  the beginning, because starting later could change whether a coin is blocked.
  This is fine for backtests. `signalbot scan` took **54 seconds** in total, and
  it loads OI even when it then finds that the candles are stale. Make it faster
  before using it for live alerts.
- **Full live scan not tested:** the collector is off, so the real scan stopped
  because BTC's latest candle was missing, as it should. Scanning was tested
  only with made-up data.
- **OI and volume units:** they haven't been confirmed to count contracts the same
  way. The low block rate suggests they're comparable, but doesn't prove it.
- **Live warm-up:** the live scanner needs about 100 days of candles, including
  holdout dates. It's the only package allowed to use `live_scope`, and only for
  the current time. It must never calculate returns.
- **Funding gaps:** recorded gaps were found using later data. They can only make
  funding unavailable, never change a rate. The overdue rule doesn't need them.
- Known data limits are in the plan and the data-quality report.
