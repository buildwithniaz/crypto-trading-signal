# Phase 2 progress

Read this first when resuming, then the approved plan in
[phase-2-plan.md](phase-2-plan.md). Phase 2 is merged into `main`.

**Commit hashes in these notes are from before the history was rewritten.** Find
the new ones in [commit-map.md](commit-map.md).

## Rules that are easy to miss

- **Ask before opening the holdout** (2026-09-01 to 2026-11-29). **It isn't
  approved.** The user approved the 15m and funding download only for dates
  before it. Don't add holdout data to the database.
- **Use this wording in the README, these notes and any future holdout report:** "No
  strategy backtests have been run on the holdout. Some data from those dates was
  used for data-quality checks and early watchlist work." Don't call the holdout
  unused or completely unseen. If an approved holdout backtest is run, update the
  first sentence but keep the second.
- Real backtests only through `signalbot develop`, or `signalbot buy-and-hold` for
  only the baselines. They need committed code, and
  log every run in `phase-2-trials.jsonl`. Commit that log after every run,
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
| 9. Walk-forward, baselines and development report | **Done: no edge found, and all five strategies were rejected.** Buy-and-hold was fixed and rerun. Start at "Round 1 finished" |
| 10. Review, then the holdout if approved | **Reviewed. The holdout stays locked,** because no strategy qualified |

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

This was followed by the second run (see below). The holdout hasn't been opened.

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

**Fixes:** made in `15ba070`. See "Step 9: second run".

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

### Step 9: second run (30 November 2026)

The approved plan for this run is in `463a0f3`.

**Done**
- **Commits:** `d14018a` has the result hashes and the archived first report.
  `15ba070` has both fixes, their tests and the report changes. All 1,191 tests
  passed and none were skipped (3 opt-in live tests not run). `ffede71` has the
  run's original report and log.
- **Slippage fix:** fills use the latest known conditions from before the fill
  (`fill_atr` and `fill_volume`). If the fill candle's true range is unknown,
  `bar_range` is estimated from the last traded close. It's only estimated once
  ATR has been known, so fills without any known conditions keep the 50% limit.
  If only the earlier values are unknown, a fill still uses its own candle's
  values, as before. **Entry decisions haven't changed.**
- **Buy-and-hold fix:** it skips funding for coins it doesn't hold, and refuses
  results that aren't finite numbers.
- **Tests:** results without missing candles match the `d1efd24` hashes exactly
  (`test_unchanged_results.py`). Putting the old slippage bug back made 19 tests
  fail, and putting the old funding bug back made 1 test fail.
- **Report:** it has the cost diagnostic, checks for extreme fills, and a comparison
  of both runs (`research/compare_runs.py`). Every training score from both runs is in
  `phase-2-development-report-training-scores.csv`.

**Result: no edge found. All five strategies were rejected.**
- The second run had 378 tests and no failures. Afterwards there were **176 rule
  variants**, 758 runs (including a replay of each run) and 230 logged variants.

| Strategy | Trades | Gross R | Net R |
|---|---|---|---|
| A-1h | 0 | - | - |
| B-30m | 95 | -0.054 | -0.295 |
| B-1h | 390 (was 206) | +0.038 | -0.096 (was -0.242) |
| C-30m | 0 | - | - |
| C-1h | 0 | - | - |

- **The first run's bug changed a choice.** B-1h now trades period 6, because its
  training result went from -0.033R to +0.0045R. The report explains every change.
- **Training, not evidence of an edge:** 141 of 286 main results are above 0 before
  costs, and 6 are above 0 after costs.
- **Every check on the strategy results passed,** including an exact replay. No fill
  was above 5.6%. The report's last section has the details.

**Another bug: buy-and-hold used leverage.** Funding could make cash negative, and
nothing was sold to cover it. BTC reached 1.35x exposure. Tests checked that buying
didn't borrow, but not funding. The bug is now fixed (see the next section).

### Round 1 finished (30 November 2026)

**Round 2 comes next. Start at "Round 2" below.**

**The user's decisions**
- Fix buy-and-hold, then rerun and log only buy-and-hold. Don't rerun step 9.
- **All five strategies stay rejected, and the holdout stays locked.** No strategy
  backtests have been run on the holdout. Some data from those dates was used for
  data-quality checks and early watchlist work.

**Buy-and-hold fix** (`8af8508`; all 1,204 tests passed and none were skipped)
- If cash is negative after funding and any rebalance, `_Account.cover` sells just
  enough at the next open to bring it back to zero, **after that sale's slippage and
  fee**. It sells the largest holding first. Each sale is at least the $10 minimum
  order, or the whole holding if that's smaller. If nothing is trading, it tries again
  on the next candle.
- It never shorts, so exposure can't be above 1x unless cash is negative. Each result
  now includes its lowest cash and highest exposure.
- **`signalbot buy-and-hold`** (`research/hold_run.py`) logs each baseline and writes
  `phase-2-buy-and-hold-report.md`. It shares its data loading and logging with
  `develop`. Baselines don't count as rule variants.
- **Checked:** 10 new or updated tests failed before the fix. With the new sales
  turned off, results still match the saved hash. The backtest hashes also match. One
  older test expected the bug, so its expected value was corrected, with the
  calculation shown.

| Baseline | Return (was) | Max drawdown (was) | Highest exposure (was) |
|---|---|---|---|
| BTC | +142.5% (+140.1%) | 54.6% (61.7%) | 1.000x (1.352x) |
| Each month's watchlist | -25.4% (-25.1%) | 82.4% (82.4%) | 1.000x (1.037x) |

- Cash never goes below zero. A separate, simplified estimate gives BTC +142.3%. The
  watchlist has no separate estimate.
- Run 2's settings, data and watchlists were used again. The log now has **176 rule
  variants**, 760 runs, 0 failures and 231 logged variants. The extra logged variant
  is the buy-and-hold baseline, which is a test procedure.

**Backup**
- **File:** `crypto_signals_2026-11-30_120037Z.dump` (204,058,129 bytes), in a private
  backup folder outside the repository, with its SHA-256 hash beside it. The two older backups are still there.
- **Checked with a full restore:** it was restored into a temporary container with no
  network access, using the same image. `pg_restore` had no errors. **All 18 tables
  match the live database,** both in row counts and a hash of every row. The schema,
  triggers, permissions, and time-series tables and chunk counts also match. The live
  data didn't change during the backup. The temporary container and its data were
  deleted.
- **To restore:** use the `timescale/timescaledb:2.28.3-pg17` image and an **empty**
  database. Roles and passwords aren't in the backup, so first create the owner,
  `signalbot_research` and `signalbot_readonly` roles. Create the `timescaledb`
  extension and run `SELECT timescaledb_pre_restore();`. Then run `pg_restore` as the
  owner, followed by `SELECT timescaledb_post_restore();`. Finally, reset the
  passwords with the two `scripts/create_*_user.py` scripts. The test used roles that
  couldn't log in, so **it didn't test logins or the password scripts.**
- **Limits:** the backup is on the same drive as the database, so it won't help if
  that drive fails. It doesn't include `.env`, the code or the trial log. The code and
  trial log are in Git, on the same drive. **Copy the backup and the Git repository
  to another drive.**

**For round 2**
- **Costs are the main problem.** In training, they averaged about 0.16-0.20R per
  trade, while average gross results were only -0.020R to +0.017R.
- **Use `signalbot develop` carefully.** It runs all five strategies and all 88
  variants again, and replaces this report. Its text and comparison are also about
  these two runs, so they need to change first. Keep this report under another name.
- **Random entries** often couldn't match the number of trades (797 of 1,000
  simulations for B-1h). Decide whether to change this before seeing new results.
- **This data has now been used for 176 variants.** Every new idea adds to that count,
  so it's harder to tell a real edge from luck.

### Publishing (30 November 2026)

- **History:** only the names, emails and hashes changed in the first 40 commits.
  [commit-map.md](commit-map.md) has the checks and both sets of hashes. **Don't
  update old hashes in the trial log, reports or research code.**
- **Reports:** the development reports call the holdout "still unused", which is too
  broad. They haven't been edited, so the README explains this. **Before creating
  another report, fix that wording in `research/dev_report.py`.** Any change there
  counts as new rules, so it needs the user's approval.
- **Data:** the repository doesn't include raw exchange datasets. One test has 9
  rounded, real WLD open interest readings from 15 October 2026. The user decided to
  keep them.
- **Claude Code:** `.claude/settings.json` blocks CCXT's 10 tools that can make
  changes. It only works in Claude Code, so never add exchange keys.
- **Public access:** the user must say "make it public" before the repository is made
  public. Then turn on GitHub's private vulnerability reporting, which `SECURITY.md`
  needs.

## Round 2 (branch `feat/round-2`)

**START HERE in a new session, then read the approved plan in
[phase-2-round-2-plan.md](phase-2-round-2-plan.md).** Don't change its rules. Publishing
is paused, so don't push.

**H2 is finished:** the user accepted both rejections on 2 December 2026. H2a and H2b
had their **one** real-data run, under the [H2-only note](phase-2-round-2-h2-run-note.md)
(see the [report](phase-2-round-2-report.md) and the results below). **Don't run them
again or change their rules or limits.**

**STOPPED for the user's review (3 December 2026): round 2 found no edge.** All four
strategies had their one real-data run, and all were rejected. H1 and H3 ran once, with
the user's approval, after the grouped calibration passed (see the
[H1/H3 report](phase-2-round-2-h1-h3-report.md) and the results below). **Don't run any
round 2 strategy again or change its rules or limits.** The holdout stays locked. **Don't run
Alembic from this folder:** migration 0008 (bot schema) was applied from the Telegram
worktree. The integration tests run Alembic on a temporary database, so they need the
user's OK.

**H1 and H3 are on hold.** The calibration reached H3's stop limit, and H1 uses the same
random test. The four decisions in the
[grouped matching plan](phase-2-round-2-grouped-matching-draft.md) were approved and
committed before the H2 run (`8800b9f`). **Don't build or run it until the user says to,
and don't use H2's results to change it.**

**Decisions (30 November 2026):** 1-5 are approved as recommended, and **6 was changed**.
A strategy that passes every development test but can't be confirmed by the holdout may
use paper trading as its confirmation test on new data. **Before it starts, the user must
approve a separate plan with its pass rules. No real-money signals until paper trading
passes.**

| Step | Status |
|---|---|
| Plan committed by itself | Done (`285d99d`), before any code |
| 1. Holdout wording, new features and look-ahead tests | Done (`fe996e2`) |
| 2. H1 and H3 signals, exits, walk-forward and random matching | Done (`2d231c9`) |
| 3. H2 scores and portfolio | Done (`6defc17`) |
| 4a. Calibration script, with its stop rule set before running it | Done (`11a86b5`) |
| 4b. Pass rules, log, command, report and full made-up run | Done (`4af9dcc`, `0057c8c`) |
| 4c. Calibration | **Finished: STOP.** H3 clustered reached its limit |
| 4d. Grouped random comparison (H1 and H3) | **Built and frozen** (`f5757f6`), as approved in `8800b9f`. Round 2 tests: 128 passed. **Calibration passed** (no limit reached), but waves was close |
| 7. One real run of H1 and H3, then **STOP for the user's review** | **Done (`da040e1`): both rejected.** The trial count went from 184 to 196. Waiting for review |
| 4e. H2-only note and code | Done. The note was committed by itself first (`dde7cd9`) |
| 5. Review, full tests and final code (H2 only) | Done: **1,380 passed and none were skipped** (3 opt-in live tests not run). Everything the calibration loads matches `0057c8c` |
| 6. One real run of H2a and H2b, then **STOP for the user's review** | **Done (`d7d5fbf`): both rejected.** Waiting for review. The trial count went from 176 to 184 |

**Built**
- **Starting tests:** 1,204 passed and none were skipped (3 opt-in live tests not run).
- **`setups/slow.py`:** H1 and H3. They're not in `STRATEGIES`, so round 1 and the live
  scanner don't use them.
- **Exits:** signal columns (`stop_atr`, `hold_bars`, `trail_atr`) set each trade's exit
  rules. `Entry` and `Trade` have no new fields, and every saved hash still matches.
- **`research/slow_walkforward.py`:** chooses variants, and lets test trades continue
  into the next test period. The last entry limit is based on the signal's time, so a
  15-minute delay doesn't drop the last signals.
- **`research/matched.py`:** random entries. As a check, each real trade must exactly
  match its own random entry, or the code stops.
- **`research/resampling.py`:** p-values, Sharpe ratios and the block bootstrap.
- **`setups/relative_strength.py`:** H2's scores and weights.
- **`backtest/rotation.py`:** H2's portfolio engine. It checks that every coin's result
  adds up to the total, and refuses results that aren't finite.
- **`research/rotation_study.py`:** H2's decisions, walk-forward and random portfolios.
- **`research/round2_rules.py`, `round2.py`, `round2_report.py` and `round2_run.py`:**
  pass rules, logged runs, the report and the `develop-round-2` command. Before it
  starts, the command checks the plan, code and log. Baselines must match round 1
  exactly before any strategy runs.

**Calibration results (1 December 2026)**

These are from `scripts/calibrate_round2.py` with code from `0057c8c`, using **only
made-up prices without an edge**. Each case has 400 markets, and all of them could be
tested. It took about 8.5 hours. The full output is in `logs/calibration-round2.txt`
(not in Git).

| Case | Random (1%) | Bootstrap (5%) | Both (1%) | Minutes | Result |
|---|---|---|---|---|---|
| H1 separate | 7 | 22 | 7 | 94.0 | OK |
| H1 clustered | 8 (only shown) | 17 | 8 | 102.4 | OK, 1 below the limit for both |
| H3 separate | 2 | 15 | 2 | 71.7 | OK |
| **H3 clustered** | 10 (only shown) | 15 | **9** | 84.8 | **STOP** (p = 0.0208) |
| H2a | 3 | 8 | 0 | 68.5 | OK |
| H2b | 3 | 4 | 2 | 91.2 | OK |

- **Columns:** the number of markets that passed each test, with the intended rate in
  brackets. "Both" means passing both tests. For H2, "Random" means passing after all
  costs **and** before fees and slippage, so it can pass less than 1% of the time.
- **Stop limits:** 9 passes for a 1% rate and 28 for a 5% rate. These come from the stop
  rule set before the run. Its final line was "STOP: a rate is too high, so ask the user."
- **Combined clustered results:** for H1 and H3, 17 of 800 markets passed both tests, when
  about 8 were expected (p = 0.0035). This was only combined after seeing the results.
- **Likely cause, not proven:** each trade's random time is picked separately, so trades
  that happen together aren't kept together. The bootstrap stopped only 1 of the 18
  clustered markets that passed the random test.
- **User's decision:** don't loosen any limits or rerun with new random seeds. Write a
  draft plan to keep clustered trades together, with the same pass limits and new
  calibration checks fixed before any rerun. **No code changes and nothing on real data.**
- **Watchlist check:** all 42 saved development lists (March 2023 to August 2026) have
  exactly 20 different coins. This only counted coins. It didn't load any prices, signals
  or holdout months.

**H2 real-data results (1 December 2026)**

These are development results for September 2023 to August 2026, after all costs. They
come from commit `ea7074e`, which has the final code from `a82e861` plus progress notes.

| | H2a | H2b | BTC buy and hold |
|---|---|---|---|
| **Decision** | **Rejected:** failed 12 of 14 rules | **Rejected:** failed 2 of 14 rules | - |
| Total return | -74.8% | +138.6% | +142.5% |
| Sharpe ratio | -0.55 | 1.10 | 0.86 |
| Max drawdown | 90.7% | **44.3% (limit 30%)** | 54.6% |
| Positive test periods (at least 7 of 12) | 2 | **6** | - |
| Random coins, p (at most 0.01) | 0.3726 | 0.0100 (10/1,001) | - |
| Yearly gross, slippage, fees, funding, net | -26.6, 3.6, 1.7, +1.5, -30.5% | +31.3, 4.8, 2.3, +9.4, +33.5% | - |
| Rebalances and orders per week | 0.79 and 2.56 | 0.88 and 5.78 | - |

- **H2b isn't close enough to count as a pass.** It just met both random tests' limits:
  p was 10/1,001, so one more random portfolio at least as good would have failed either
  one. These dates aren't fresh, and 184 rule variants have now been tried.
- **Most of H2b's profit came late:** the last two test periods made +46.8% and +49.9%.
  Multiplying the separate returns, the first 10 gave only +8.4%, and the first 8 (to
  August 2025) lost 11.2%. It also lost 18.8% in 2024. LAB, FARTCOIN and 1000PEPE made
  86.6 of the 100.7 percentage points of added profit (before compounding). **These
  splits were chosen after seeing the results.** They don't replace the pass rules.
- **Risk:** the highest exposure was 1.41x. The shorts have no stops, liquidations aren't
  modelled, and slippage isn't calibrated. Funding received was about 9.4% a year.
- **Chart jumps:** the charts jump around New Year 2024 and in June 2026. The stored TRB
  and LAB candles have large moves then, across many high-volume 15m candles. They don't
  look like single bad candles, but they haven't been checked against another source.
  **How much each coin affected the jumps wasn't measured.** The 2024 peak is the starting
  point for H2b's 44.3% drawdown. No drawdown was recalculated without it, and the rule
  doesn't allow leaving it out. This check only read development candles.
- **Checks:** 22 runs (2 baselines and 10 for each strategy), and none failed. Both
  baselines match round 1 exactly. Every new log entry has the right code, plan and note,
  and the log's hashes are valid. The main results in the report match the log. H1 and H3
  weren't run, and the holdout wasn't used.
- **Trial log line endings:** the first 1,520 lines of the local copy had Windows line
  endings (CRLF), from before the rule that keeps Git's copy on LF. Only those line
  endings were changed. Every entry stayed the same, and **Git shows 44 new lines and no
  changed lines**. The original file is saved, unchanged, as
  `logs/phase-2-trials-after-h2-run-original-bytes.jsonl` (not in Git).

**H1 and H3 real-data results (3 December 2026)**

These are development results for September 2023 to August 2026, after all costs. They
come from commit `5b63084`, with no uncommitted changes. The run took 5.5 minutes.

| | H1 (funding extremes) | H3 (4h breakouts) |
|---|---|---|
| **Decision** | **Rejected:** failed 9 of 11 rules | **Rejected:** failed 9 of 11 rules |
| Trades, and trades per week | 262, 1.67 | 322, 2.06 |
| Average R: gross, then net | -0.099R, then **-0.124R** | +0.017R, then **-0.022R** |
| Profit factor (needs 1.2) | 0.62 | 0.95 |
| Positive test periods (needs 7 of 12) | 1 | 5 |
| Grouped random test, p (needs at most 0.01) | 0.6973 | 0.8911 |
| Groups (largest), and groups that needed any regime | 135 (4), and 33 | 218 (4), and 18 |

- **Neither strategy was close to passing.** H1 lost money even before costs. H3 made a
  little before costs, but costs were larger. Both did worse than the median random
  entry. Both had enough trades, and a final variant qualified, but those were the only
  rules they passed. Training results looked better, especially for H3, but test periods
  didn't confirm them.
- **Every random group was matched,** and none had fewer than 30 shifts.
- **Clustering, added to the report after the run at the user's request.** It changes
  no result. With 3 days, 93% of real trades had another coin's trade nearby, close to
  the made-up waves cases (99-100%). Fewer were in 24-hour groups: 78% for H1 and 58%
  for H3, compared with 88% for waves. So the real signals were strongly clustered.
  Neither strategy got near the random test's limit anyway.
- **Checks:** 26 runs (2 baselines, 14 for H1 and 10 for H3), and none failed. Both
  baselines match round 1 exactly. Every new log entry has the right code, plan and
  grouping document, and the log's hashes are valid. The saved trades match the logged
  counts and averages. The H2 report wasn't touched, and the holdout wasn't used.
- **Tests before the run:** all 1,412 passed, none were skipped, and the 3 opt-in live tests
  didn't run. The integration tests ran on temporary databases only. A new guard refuses
  any database that isn't a temporary `signalbot_test_` one, or has the real database's
  name. The real database stayed at migration 0008.
- **Trade file:** `.gitignore` excludes `*.csv`, so `phase-2-round-2-h1-h3-trades.csv` was
  committed with `git add -f`.

**Grouped calibration results (3 December 2026)**

This used `scripts/calibrate_round2.py` with the code frozen in `f5757f6`, from commit
`4206d10` with no uncommitted changes. It used **only made-up prices without an edge**,
with 400 markets for each case and 999 random runs. All 3,200 markets could be tested.
It took 12.9 hours (20:10 to 09:05 local time). The final line was "No limit was
reached." The full output is in `logs/calibration-round2-grouped.txt` (not in Git). The
first calibration's output is now `logs/calibration-round2-first.txt`.

Each case shows passes for the random test, the bootstrap and both. The limits are 9, 28
and 9.

| Case | Random | Bootstrap | Both | Groups | Largest group | Minutes |
|---|---|---|---|---|---|---|
| H1 separate | 4 | 20 | 4 | 152.4 | 2.4 | 104.8 |
| H1 clustered | 1 | 16 | 1 | 82.3 | 4.3 | 121.6 |
| H1 nearby | 1 | 17 | 1 | 84.2 | 4.0 | 114.7 |
| H1 waves | 5 | 24 | 5 | 75.4 | 3.8 | 89.7 |
| H3 separate | 4 | 15 | 4 | 104.2 | 2.2 | 84.2 |
| H3 clustered | 4 | 16 | 4 | 55.6 | 3.8 | 98.1 |
| H3 nearby | 2 | 16 | 2 | 56.6 | 3.6 | 91.5 |
| H3 waves | **8** | 26 | **8** | 50.5 | 3.4 | 70.4 |

- **Groups and largest group** are averages for each market. No group ever needed the
  wider regime search, because made-up markets have only one regime.

H1 and H3 combined use 800 markets for each type. Their limits are 14, 51 and 14.

| Type | Random | Bootstrap | Both |
|---|---|---|---|
| Separate | 8 | 35 | 8 |
| Clustered | 5 | 32 | 5 |
| Nearby | 3 | 33 | 3 |
| Waves | **13** | **50** | **13** |

- **The fix worked for trades at the same time:** H3 clustered fell from 9 passes for both
  tests to 4, and H1 clustered fell from 8 to 1. Each old market's trades matched the old
  script exactly, so the change came only from the new matching.
- **Waves were close to their limits:** combined, they were 1 below each limit, and H3
  waves alone was 1 below. This was expected in the approved document, because 24-hour
  groups only partly cover waves. It still counts as a pass under the approved rule.
  **Real H1/H3 results should be read with this in mind.** The pass rate could be above
  1% when signals arrive in waves over several days.
- **What isn't covered:** made-up markets have one regime and always-allowed coins, so
  regime matching and coin-list changes weren't tested. Each case used one fixed variant,
  so choosing variants wasn't tested either. A pass doesn't prove the rate is right.
- **Tests after the calibration:** all 1,269 unit tests passed, with none skipped. They
  include round 1's saved hashes. **The integration tests weren't run,** because they use
  Alembic, which the user said not to run from this folder. **They need the user's OK
  before any real-data run.**

**Grouped matching: how it was built (2 December 2026)**

- **`research/matched.py`:** trades form groups: any trade whose signal is less than 24
  hours after a group's first signal, in the same fold. Each group draws one shift, in 4h
  steps, and every trade in it moves by that shift. With fewer than 30 shifts, the whole
  group uses any permitted regime. If it still has fewer than 30, the strategy fails both
  tests. A shift of 0 must reproduce every real trade exactly. Each trade's possible
  times use exactly the same code as before.
- **Checks against the old method:** exact copies of the old matching and calibration code
  are saved as `tests/unit/matched_before_grouping.py` and
  `scripts/calibrate_round2_before_grouping.py`, and their hashes are checked. With groups
  of one, results match the old method exactly. During the calibration, each old market's
  trades are checked against the old script before any new test runs.
- **Calibration script:** it runs eight H1/H3 cases, with the seeds, stop limits,
  combined checks and untested-market limit approved in `8800b9f`. H2's code is unchanged,
  and the first calibration's H2 results still count.
- **Command:** `develop-round-2` now runs only H1 and H3. Before it starts, it needs the
  complete H2 run in the log, 184 rule variants and no other round 2 runs. It checks the
  plan, the H2-only note and the grouped matching document. The report goes to
  `phase-2-round-2-h1-h3-report.md`, so the H2 report isn't replaced. **It still needs
  the user's approval to run.**
- **Bugs found by the tests before freezing:** the report would have said "184 before
  round 2" instead of 176, and an H1/H3 report would have had empty H2 sections. Both
  were fixed before the code was frozen.

**Details the plan left open for H2**, decided before seeing any returns:
- Order sizes use the decision row's close. Fills use the next open.
- If a coin isn't trading when its position must close, the order waits until it trades
  again. New or larger positions are skipped, not opened late.
- Missing funding is charged when the gap ends, on the largest value held during it.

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
