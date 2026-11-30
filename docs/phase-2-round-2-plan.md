# Phase 2, round 2 plan: slower strategies

**Status: approved on 30 November 2026.** Decisions 1-5 use the recommended
defaults. **Decision 6 was changed by the user** (see below). This file was
committed by itself, **before any code was written**. It's based only on the docs,
the code and round 1's results. For this plan, the database wasn't queried, and no
signals or returns were calculated.

Round 1's rules in [phase-2-plan.md](phase-2-plan.md) still apply unless this plan
changes them.

## Decisions (all approved, with a change to 6)

| # | Decision | Approved |
|---|---|---|
| 1 | **Relative strength (H2).** Ranking by return relative to BTC gives the **same order** as ranking by plain return, because every coin is compared with the same BTC return. | Make BTC matter with a zero line: buy only coins that beat BTC, and short only coins that lag it. Empty slots stay in cash. |
| 2 | **H2 portfolio limits.** H2 has no stops, so the 0.5% risk per trade and 2.5% open risk limits can't apply. H2b holds up to 6 coins, but the limit is 5. | Allow these exceptions for H2 in backtests only. Keep at most **3 coins in each direction**, and at most 1x total position value at each rebalance. H2b also skips the rule that blocks altcoin longs when BTC is in a downtrend, because that would leave only its shorts. H2a keeps that rule. |
| 3 | **Limit (maker) entries.** In the cost example below, they save at most about 0.013R per trade. They also add a fill model we can't calibrate. | **Leave them out.** The appendix keeps the rules that were considered, but they **aren't part of round 2**. |
| 4 | **Trades across test periods.** H3 trades can last 20 days. Round 1's rule would stop new entries for the last 21 days of every 3-month test. | Let H1 and H3 test trades continue into the next test period, and count them in the period they entered. Training trades must still finish before testing starts, and every trade must finish before the holdout. |
| 5 | **Pass rules** | Use the rules below. H3's minimum falls from 100 trades to 60, and other tests get stricter. |
| 6 | **Holdout.** It's only 89 days, so it probably can't confirm strategies this slow. | Keep the recommended holdout rules for H1 and H3, and don't open it for a test that can't give a clear answer. **Changed by the user:** if a strategy passes every development test but the holdout can't confirm it, it may use **paper trading** as its confirmation test on new data. See "Holdout rules" for the conditions. |

## Strategies and variants

There are **4 strategies and 20 variants**. Each strategy is judged separately.

| Strategy | Choices to test | Variants |
|---|---|---|
| **H1** funding extremes | 5% or 10% extreme × 24 or 72-hour hold × top 10 or top 20 | 8 |
| **H2a** relative strength, long only | 7 or 30 days × top 10 or top 20 | 4 |
| **H2b** relative strength, long and short | 7 or 30 days × top 10 or top 20 | 4 |
| **H3** 4h trend following | 60 or 120-bar channel × 3 or 5 ATR stop, top 10 only | 4 |

- **Order:** variants are listed with the first choice changing slowest. Within each
  choice, the order is the one shown above (for example, 5% before 10%). Ties go to
  the earlier variant.
- **Trial count:** it goes **from 176 to 196**. If any rule code or settings change
  after real runs start, all the variants that run again count again. The universe
  is part of each variant's name.
- **Universe:** top 10 means ranks 1-10 on that month's saved watchlist, and top 20
  means the whole list. Coins must be on it when the signal or rebalance happens. Your
  H3 rule says top 10 only, so H3 doesn't test the top 20.
- **Not included:** OI, filter comparisons, always-included coins and daily
  rebalancing.

### Rules for H1 and H3

- Signals appear only when a 4h bar closes, using only data known then. Entry is at
  the next 15m open. **ATR is the 4h ATR 14** at the signal.
- Trades are allowed in trend-up, trend-down and range, in both directions. Unknown
  and chaos mean no trades. Altcoin longs stay blocked when BTC is in trend-down.
- **No profit target.** This replaces round 1's 1.5R or 2.5R targets. A target would
  cut off H3's large wins, and it would add another choice to H1.
- The initial stop is a set number of ATR (k) from the signal close. At the expected
  entry price, it must be **k ± 0.5 ATR** away. This replaces round 1's limit of
  0.5-2.5 ATR for these strategies only.
- Costs, sizing and other portfolio limits are the same as round 1, including the
  0.2R cost limit. Open risk always counts each trade's initial risk, even after its
  stop has moved.

### H1: funding extremes

*Why it might work:* one side is paying a lot to hold its positions, and price isn't
rewarding it. That side may have to close. These are the short rules, where the
crowd is long. Longs use the opposite rules.

1. **Extreme funding:** `funding_8h` is above 0, and higher than at least **90% or
   95%** of the coin's previous 90 days (`funding_above`). Longs need funding
   **below** 0 and the same limit using `funding_below`. Being extreme isn't enough:
   the crowd must also be paying. These features and their funding delay are already
   tested.
2. **Start:** an episode starts at the first 4h close with extreme funding. The level
   is the highest high of the 6 bars (24 hours) ending with that bar. All 6 are needed.
3. **While funding stays extreme at each 4h close:** if a bar's high is above the
   level, that high becomes the new level and the count goes back to 0. Otherwise, add
   1 to the count.
4. **Signal:** short at the first close where the count is **at least 3** (12 hours
   without a new high) and the regime allows it. There's one signal per episode. If
   the trade is then skipped because of costs or limits, the signal is still used.
5. **End:** the episode ends when funding is no longer extreme or is unavailable, or
   when a 4h bar is missing. The next extreme close with all 6 bars starts a new one.
6. **Exit:** a fixed **3 ATR** stop, or after **24 or 72 hours**.

Testing 5% and 10% also shows whether more extreme funding has a stronger effect. If
the idea is right, it should. This is shown in the report but isn't a pass rule.

### H2: relative strength

*Why it might work:* investors react slowly, and money keeps moving into the leading
coins. H2b tries to remove most of the overall market's movement.

1. **When:** rebalance every **Monday at 00:00 UTC** and at the start of each training
   or test period. Decisions use the 15m bar that just closed. Orders fill at the next
   open. Weekly was chosen before seeing results because daily can cost up to 7 times
   as much.
2. **Score:** `(coin price / coin price L days ago) / (BTC price / BTC price L days
   ago) - 1`, using 15m closes. L is **7 or 30**. If any of the four prices is missing,
   the coin can't be chosen. Older prices are never used instead.
3. **Coins:** they must be in the universe and have traded in the latest bar. They
   also need known volume, and a regime that isn't unknown or chaos. BTC is never
   chosen. For H2a, longs also can't be blocked by BTC's trend-down.
4. **H2a:** buy up to **3** coins with the highest scores above 0. Each gets 1/3 of
   equity, and empty slots stay in cash.
5. **H2b:** n is the smallest of 3, the number of coins with scores above 0, and the
   number below 0. Buy the n highest and short the n lowest, each at 1/6 of equity. The
   long and short values match at each rebalance, with at most 0.5x on each side. If n
   is 0, hold nothing.
6. **Ties:** the coin with the better watchlist rank goes first.
7. **Sizes:** use equity at the decision, leaving 0.5% of each target in cash for
   costs. Each order is limited to 5% of median 15m dollar volume. If any order
   that adds to a position is above that limit, scale **all targets** by the same
   amount until it fits. Orders that reduce a position aren't limited, because it
   must be possible to close. Adjust coins back to equal weights. Skip changes under
   the $10 minimum, unless they close a position.
8. **Between rebalances:** there are no stops. A coin that leaves the watchlist is
   closed at the next rebalance. After **24 hours** without trading, its position
   closes at the last traded price with 3x slippage.
9. **No hidden leverage:** H2a sells to cover any negative cash after funding, as the
   corrected buy-and-hold does. H2b can drift above 1x as prices move, and the report
   shows its highest value. If equity reaches 0, the account is closed and the test
   fails.
10. **Funding:** charge or pay every open position. If a coin is traded at a
    settlement, use the **worse** result for its old and new sizes, and never credit a
    payment. Missing funding uses round 1's cautious cost for any overlapping position.
11. **Periods:** **every training and test period starts and ends with no positions.**
    The final close uses the last 15m close in the period, with normal costs. Equity
    carries over between test periods. This adds some cost, but keeps each period's
    result separate.

### H3: 4h trend following

*Why it might work:* large crypto trends can build over days or weeks. A trailing
stop limits losses and lets large wins run. These are the long rules. Shorts use the
opposite rules.

1. **Signal:** the 4h close is above the highest high of the previous **60 or 120
   bars** (10 or 20 days), not including the current bar. The previous close must not
   have been above its own channel. All the bars needed for both checks must exist.
2. **Stop:** it starts **k = 3 or 5 ATR** below the signal close. At each 4h boundary
   after entry, it can rise to the highest close at a 4h boundary since the signal
   (including the signal close) - k × ATR. Each close is the 15m close at that
   boundary, and the ATR is always the one from the signal. The stop never moves
   away. A new stop applies **from the next 15m bar**, never the one that set it. A
   missing or untraded close leaves it unchanged.
3. **Exit:** at the stop or after **20 days**. Data for a coin continues for one month
   after its last watchlist. That's at least 28 days, so 20 days plus the 24 hours used
   if trading stops always fits. This can cut off the longest trends.

## Choosing variants

Use the same 12 periods as round 1: 6 months of training, then 3 months of testing.
Only training results choose a variant. If none qualifies, **that period isn't traded
and counts as not positive**.

| | Training result used | Minimum to qualify |
|---|---|---|
| H1 | Highest average net R, above 0 | 30 trades (same as round 1) |
| H3 | Highest average net R, above 0 | **20 trades** |
| H2a, H2b | Highest net Sharpe ratio, above 0 | **60 days with positions** |

- H3 and H2 get new minimums because they trade less. These only decide whether a
  variant can be **tested**. Passing needs much more.
- The same rules choose each final variant using the last 6 months before the holdout.
- **No entries near the end of training:** the last 97 hours for H1 and the last 505
  hours for H3. That's the longest hold, 24 hours in case trading stops, and 1 hour to
  spare. The same limits apply at the end of the last test period. H1 and H3 can't use
  data after training to score a training trade, and the code stops if they do.
- **Sharpe ratio:** average daily net return / its standard deviation × √365, with no
  interest on cash. Days without positions count as 0.

## Random comparisons

This is fixed before seeing results. Both methods use 1,000 simulations and saved
random seeds. The random test uses `p = (1 + simulations that are at least as good) /
1,001`.

### H1 and H3: exact matching

Round 1 added random trades to a portfolio. Cost and portfolio limits then rejected
some, so trade counts often didn't match. The new method can't have that problem:

1. For each trade the strategy took, list every 4h close in the same test period with
   the **same coin, direction and regime**. The coin must also be in that period's
   chosen universe. Keep only times that pass all the entry rules except the
   signal itself and the portfolio limits. Longs must also be allowed.
2. Use the same equity as the real trade to size each random trade, along with the same
   stop distance in ATR, exits and costs. The strategy's own result doesn't change.
   Entries in the last 97 or 505 hours of the final test period aren't allowed.
3. Draw 1,000 times for each trade, with replacement. Simulation number s uses draw s
   for every trade. **Each simulation then has exactly the same number of trades** in
   every group. The real signal times stay in the list, which is cautious.
4. If there are fewer than 30 possible times, allow any permitted regime. The report
   shows how often this happens. If there are still fewer than 30, **the strategy fails
   this test**. No trade is dropped.

**Trades at the same time:** real signals often appear together across coins, but
random ones don't. That makes random averages vary too little, so beating them alone
would be too easy. So there's a second test: for each trade, take its R minus the
average R of its 1,000 random trades, and use the bootstrap below. Portfolio limits
aren't applied to random trades because they're what caused the mismatches. The trades
being matched already passed them.

### H2: random coins

Each simulation uses the strategy's chosen variants, universes and rebalance times. It
also uses the same **number of longs and shorts**, weights and costs. Coins are
random, but must pass every rule except the score's position and its sign.

Random coins would normally change more often and cost more, making them too easy to
beat. So at each rebalance, each side randomly keeps as many old coins as the real
strategy kept. If too few are still allowed, it keeps all it can, and the report shows
the difference. To make this fair, the strategy must beat the random portfolios **both
after all costs and before fees and slippage**. Funding is included both times.

### Bootstrap

Resample 28-day blocks of test days 10,000 times. This is longer than the longest
trade. Blocks start on any day and can wrap around from the end to the start. Days
without trades are included. Trades are grouped by their entry day, and each resample
uses total value / number of trades. Resamples without trades are left out of the
results, but if there are more than 1%, the test fails. The **5th percentile must be
above 0**.

## Pass rules for development

A strategy must pass **every** rule. A value that can't be calculated never passes.

### H1 and H3

| Test | Round 1 | Round 2 |
|---|---|---|
| Average net R | Above 0 | Above 0 |
| Profit factor | At least 1.2 | At least 1.2 |
| Trades | At least 100 | **H1: 100. H3: 60** |
| Positive test periods | 7 of 12 | 7 of 12, **and each needs at least 3 trades** |
| Random entries | Above the 95th percentile | **p at most 0.01**, with exact trade matching |
| Better than its matched random trades | - | **New:** 5th bootstrap percentile above 0 |
| Entry 15 minutes later | Average above 0 | Average above 0 |
| 2x slippage | Report only | **Average above 0** |
| Without its best coin, then without its best test period | - | **New:** average above 0 both times |
| Final variant | Must qualify | Must qualify |

### H2a and H2b

| Test | Requirement |
|---|---|
| Result after all costs | Total return above 0 and **Sharpe ratio of at least 1.0** |
| Time with positions | At least **365 of 1,096 days** |
| Test periods | Positive in at least 7 of 12, each with at least 21 days with positions |
| Random coins | Sharpe ratio: **p at most 0.01** after all costs, and also before fees and slippage |
| Return not explained by BTC | Average daily return - beta × BTC's daily return: **5th bootstrap percentile above 0**. Beta is calculated again for each resample. BTC's price return is used, without its costs or funding. |
| Entry 15 minutes later | Sharpe ratio above 0. The target sizes don't change. |
| 2x slippage | Total return above 0 |
| Without its best coin, then without its best test period | Average daily return above 0 both times. "Without a coin" means removing its profit and costs but leaving the other trades unchanged. |
| Max drawdown, using 15m closes | H2a: no worse than BTC buy-and-hold. H2b: at most 30%. |
| Extra test | H2a: higher Sharpe ratio than BTC buy-and-hold. H2b: **BTC beta from -0.2 to +0.2**. Equal long and short amounts don't guarantee that it's market-neutral. |
| Final variant | Must qualify |

A coin's "best" result is its highest total net R for H1 and H3, or its highest total
profit as a share of each day's starting equity for H2. The same applies to test
periods, using net R or total return. The 3x slippage result is still shown but isn't
a pass rule. H1 and H3 are also shown without portfolio limits.

### Why these rules are still strict

- **Only H3's minimum number of trades is lower.** Untraded periods still count as not
  positive, so at least 7 periods need to be traded.
- **The random test is stricter:** p must be at most 0.01, instead of beating the 95th
  percentile. With 4 strategies, a 5% error limit shared between them is 1.25% each.
  That covers these four final tests, **but not all 196 variants**. The new tests don't
  fully correct for that either. Passing is a reason to look further, not proof.
- **Trades that happen together aren't counted as separate evidence.** Long resampled
  blocks allow for this, but can't make a small sample reliable.
- **One coin, one period or low slippage can't be the whole result.**
- **H2 is judged on daily portfolio returns,** because its positions overlap and aren't
  separate bets. If daily returns were independent, the standard error of a Sharpe
  ratio over 3 years would be about 0.58. So a Sharpe ratio of 1.0 is only about 1.7
  standard errors above 0, which is why it also needs the other tests.
- **These rules can reject a real edge.** That's a deliberate trade-off.

### Holdout rules

The holdout stays locked. Opening it needs **a pass on every development rule and the
user's approval**.

- **H1 and H3:** keep round 1's rules: average net R above 0, profit factor of at least
  1.0 and **at least 30 trades**. With fewer, the result is inconclusive and the
  strategy isn't approved. Before asking to open it, estimate the number of trades:
  test trades / 1,096 days × the days when entries are allowed (about 85 for H1 and 68
  for H3). If that's below 30, **don't open it**. This needs about 388 test trades
  for H1, or 484 for H3, so it's unlikely that either will reach it.
- **H2:** don't open it. Over 89 days, the standard error of a Sharpe ratio is about
  2.0, so the result couldn't confirm anything.
- **Paper trading (the user's change to decision 6):** this is only for a strategy that
  passes **every** development test but can't be confirmed by the holdout, because there
  are too few trades or it's H2. It may go to paper trading, which is then its
  confirmation test on new data.
    - **Before any paper trading starts,** a separate plan must set its pass rules:
      minimum trades or days, expectancy or Sharpe ratio limits, and maximum drawdown.
      **The user must approve that plan.**
    - **No real-money signals until paper trading passes.**
    - This isn't a way around a failed test. If the strategy fails any development test,
      or the holdout is opened and it fails, it can't use this option. Too few trades
      for a clear holdout result doesn't count as a failure.
    - No paper trading is part of this plan.

## Expected costs

This example **isn't a forecast**. It assumes a 0.5% 15m ATR, a 2% 4h ATR, a $10,000
account and $1 million of median 15m volume. With a 3 ATR stop, the stop is 6% away
and the order is about $833.

| | Estimate |
|---|---|
| Slippage for each fill: 1 + 2.5 + 1.4 bp | about 5 bp |
| Taker fee for each fill | 5 bp |
| Total to enter and exit | about 20 bp, or **0.03R** (0.16-0.20R in round 1) |
| The same, if fill-bar slippage is twice as high | about 30 bp, or **0.05R** |
| Limit entry: most it could save (3 bp fee + 5 bp slippage) | 8 bp, or **0.013R** |
| Funding for 3 days at 0.01% every 8 hours | 0.09%, or 0.015R |
| **Funding for 20 days at the same rate** | 0.60%, or **0.10R** |
| H2, if every position changes each week at 1x | about 0.2% each week, or 10% of equity each year |

- **Wider stops make costs smaller in R, but don't create an edge.** The position is
  also smaller, so the same price move gives fewer R.
- **Funding could cost H3 longs more than fees and slippage.** H1 will often receive
  funding, so the report shows its price result and funding separately.

## Known risks

- **These test dates aren't fresh.** Round 1 used them 176 times, and these ideas came
  after seeing its results. That includes altcoins doing worse than BTC (H2) and the
  funding filter results (H1). Better tests can't undo that. Only new data can.
- **Training is short:** 6 months may have only a few independent market moves, so
  variant choices could be mostly luck.
- **Few trades:** H1 and H3 might not have enough. **I won't count signals on real data
  first** or change the rules to get more. Too few trades is a valid "no edge found".
- **H2 is concentrated:** it can hold 3 coins on each side, and H2b's shorts have no
  stops. The backtest doesn't model exchange liquidations, so its real risk could be
  higher.
- **Round 1's limits still apply:** slippage isn't calibrated, today's fees are used for
  every year, some archive candles may be wrong, and it uses only Binance data.

## Code

- **Keep round 1 the same:** its strategies, log, reports and results don't change.
  `test_unchanged_results.py` must pass with the **same hashes**. They cover every field
  in `Entry` and `Trade`, so I won't add fields to either. Exit rules will be passed
  separately, with defaults that behave like round 1.
- **Features:** add 7 and 30-day returns, and the 60 and 120-bar channels, to
  `FEATURES`. Relative strength combines a coin's return with BTC's in a separate
  function. H1 uses the existing funding features.
- **Strategies:** H1 and H3 use `find_signals` in a separate `ROUND_2` list, **not
  `STRATEGIES`**. The live scanner, `develop` and their tests don't change.
- **Backtests:** add optional trailing stops, no target and custom stop limits to the
  current engine. H2 gets its own portfolio engine, using the same slippage and fee
  functions. Walk-forward uses each strategy's own entry limits.
- **Research:** add the random comparisons, bootstrap, pass rules and report. The new
  command, `signalbot develop-round-2`, writes `docs/phase-2-round-2-report.md`. It
  never replaces round 1's report. `signalbot develop` still would, so it won't be
  used.
- **Trial log:** keep adding to `phase-2-trials.jsonl`. The command refuses uncommitted
  code and logs every run before it starts, including training, random tests and
  baselines. Each entry also saves **this plan's SHA-256 hash and commit**. Before the
  first run, it checks that the log is valid and has exactly 176 rule variants. A rerun
  needs the user's approval, so it stops if any round 2 runs are already logged.
- **Holdout wording:** `dev_report.py` has two statements about the holdout. Replace
  both with the approved wording: "No strategy backtests have been run on the holdout.
  Some data from those dates was used for data-quality checks and early watchlist
  work." The new report uses it too. Nothing in existing reports changes. This happens
  before any round 2 runs, so it doesn't add to the variant count.

## Tests (synthetic data only)

- **Look-ahead:** every new feature, all 12 H1 and H3 variants, and all 8 H2 variants'
  scores and choices. Change, remove or cut off later prices **and later BTC prices**.
  Earlier results must match exactly. Versions written to cheat must be caught.
- **Choices:** changing the test data must not change any training score or choice.
  Training trades must never use later data.
- **Signals:** hand-made examples for every limit, both directions, missing bars,
  resets, one signal per episode, and top 10 or top 20 changes at month boundaries.
- **Trades:** a new stop can't apply to the bar that set it. Also test gaps, a missing
  or untraded close, coins that stop trading and both time limits. Removing the target
  or using the old settings must not change round 1.
- **H2:** hand-calculated profit, fees, funding and slippage for longs and shorts. Also
  test settlements during a rebalance, missing funding, coins that stop trading,
  scaled orders, leverage, separate test periods and delayed orders. Each coin's
  result must add up to the total.
- **Random comparisons:** trade counts must match **in every simulation**, even with
  tight cost limits. Test the wider regime search, the failure rule, coins kept between
  H2 rebalances, and that the same seed gives the same result. A made-up edge must be
  found, and a result driven by one time cluster must not pass the bootstrap test.
- **Calibration:** use many made-up markets without an edge, including trades that
  happen together, to check how often the random and bootstrap tests pass by luck. If
  it's above the intended rate, allowing for sampling error, I'll stop and ask before
  using real data. I won't change the limits without asking.
- **Pass rules and log:** test each limit exactly, each value just below or above it,
  missing values, changed plans, uncommitted code and an incorrect starting count.
  Failed runs must stay in the log.
- **Full suite:** `uv run pytest`, including the database tests. None may be skipped,
  except the 3 optional live tests.

## Report

- The plan's hash and commit, the starting and final variant counts, and every run,
  including failures.
- Every rule for each strategy, with its result and whether it passed.
- **H1 and H3:** gross, slippage, fees, funding and net in R. Also show trades per week,
  including weeks without trades, for each strategy and overall.
- **H2:** the same parts as a percentage of equity each year, plus turnover, and
  rebalances and orders per week. Orders aren't called trades.
- Training and test results for every variant, test period and coin. Training results
  are clearly labeled and **never presented as evidence of an edge**.
- BTC and monthly watchlist buy-and-hold, and the random comparisons. The baselines run
  again with the new code and are logged, but aren't rule variants. They must match the
  corrected round 1 results exactly. If they don't, I'll stop.
- Delayed entry, 1x, 2x and 3x slippage, all skipped trades and why, and extreme fills.
- Longs and shorts, years, regimes, concentration, maximum drawdown, leverage, beta
  and data warnings.

## Build order

After each step, I'll run the tests, update `phase-2-progress.md` and commit locally.
**I won't push, change CI or work on publishing.**

1. Record the decisions here and commit this plan **by itself, before any code**.
2. Fix the holdout wording. Add new features and their look-ahead tests.
3. Build H1 and H3, with signal and trade tests.
4. Build H2's scores and portfolio, with its tests.
5. Build walk-forward, the random comparisons, pass rules, logging and report. Then do
   a full run and calibration using made-up data.
6. Review the code and run the full test suite. Commit the final code, so the rules
   can't change during the run.
7. Run all four strategies on real development data **once**, with every run logged.
   Then commit the log and report, even if something fails. If there's a bug, stop and
   explain it. Don't fix it and run again without approval. A rerun with fixed code
   would count as new variants.
8. Check the report and log. **STOP for the user's review**, whether anything passes or
   not. Don't open the holdout.

## Appendix: limit entries (not part of round 2)

The user approved leaving these out. This is only a record of what was considered.
It would have added **H1-limit** as a fifth strategy with H1's 8 variants. The total would
be **28 variants**, so the trial count would be **204**. H1-limit must pass H1's rules,
including p at most 0.01. With 5 strategies, that's exactly 5% / 5. H2 doesn't use limit
entries because a missed order could leave it unbalanced. H3 doesn't because it would
miss strong breakouts and mostly fill the ones that turn back.

- Place the limit at the signal's 4h close, for the next four 15m bars. If the next
  open is already past the limit in the trade's favor, there's no trade.
- It fills only if a bar with volume goes **at least 1 bp past the limit**. Touching it
  isn't enough. The fill is at the limit, never at a better price. If it doesn't fill,
  there's no trade. If a bar is missing or has no volume, cancel the order.
- Use the maker fee with no slippage for entry, and the taker fee and normal slippage
  for exits. The cost limit is still calculated using **taker** costs, so cheaper
  entries can't allow more trades.
- The stop is active during the bar that fills the order. If that bar also reaches the
  stop, **count the loss**. An open order uses its coin's slot, a position slot and its
  planned risk, because it could fill at any time.
- If funding settles when the order fills, charge any cost but don't credit a payment.
  The time limit starts when the order is placed.
- For the delayed test, place the order 15 minutes later at the **same price**, with the
  same expiry time. Random trades use the same order rules. Only times when their
  orders fill are possible matches, just as only filled real trades are matched.
- Report how many orders fill, and compare with the market-entry version. **The higher
  result isn't chosen afterwards.**
