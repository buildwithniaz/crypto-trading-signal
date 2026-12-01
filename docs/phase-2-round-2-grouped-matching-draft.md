# Phase 2, round 2: grouped random comparison

**Status: the user approved all four decisions below on 1 December 2026, before any
round 2 strategy ran on real data.** No code has been changed for this. **Don't build
or run it yet.** That waits until after the user has reviewed the H2a and H2b run. (The
filename still says "draft" so existing links keep working.)

## Approval

| # | Decision | Approved |
|---|---|---|
| 1 | How close together trades must be to share a group | **Within 24 hours** of the group's first signal |
| 2 | The waves case | **It can stop the run** |
| 3 | The random test alone | **Checked in every H1/H3 case**, including clustered ones |
| 4 | H1 and H3 combined checks | **Added** |

- **Why it's recorded now:** H2a and H2b will run on real data first, without H1 or H3.
  This document was committed before that run, so H2's results can't affect it.
- **Don't use H2's results to change anything here.** That includes the method, cases,
  seeds and stop limits. Any change needs the user's approval, with the reason written
  down.
- **Where this document says to run "round 2" on real data later, that means H1 and H3
  only.** It still needs the user's approval after their calibration passes. H2 runs
  under its own note and doesn't run again. Together, the two runs should still take the
  trial count from 176 to 196: 8 H2 variants first, then 12 for H1 and H3.
- **Later H1/H3 run:** the command must check this document and must not allow any H2
  rerun. Its starting trial count must include the H2 run. That change waits too.
- The steps near the end don't give permission to start. **The user will say when.**

## Scope

It would replace only the H1/H3 "exact matching" steps and H1/H3 calibration in the
[approved plan](phase-2-round-2-plan.md). **That plan's file stays unchanged.**

**These stay the same:** every pass rule and limit, all 20 variants, the signals, exits,
costs, periods, holdout rules and H2. The trial count should still go from 176 to 196.

## Decisions and recommendations

| # | Decision | Recommendation |
|---|---|---|
| 1 | **How close together must trades be to share a group?** Same time only, within 24 hours, or longer | **Within 24 hours.** "Same time only" misses signals a few hours apart. A longer limit keeps more of the pattern, but fewer shifts would be possible, so more strategies would fail the test. |
| 2 | **Should the new "waves" case be able to stop the run?** It has same-direction trades spread over several days. | **Yes.** Real signals could look like this. 24-hour groups only cover part of the pattern, so **this case may well trigger the stop rule**. I'd rather find that out on made-up data. |
| 3 | **Should the random-only rate be checked in every H1/H3 case?** | **Yes.** Last time it was only shown for clustered cases. Grouping is meant to fix it, so it should be checked. |
| 4 | **Add checks on H1 and H3 combined?** | **Yes.** They can catch small problems that appear in both strategies. |

## What went wrong

In the first calibration, 9 of 400 H3 clustered markets passed both tests. That met
the stop limit, so the real run is on hold. All six results are in the
[progress notes](phase-2-progress.md).

- **Likely cause, not proven:** random times are picked separately for each trade. Real
  trades in different coins can share one market move, but their random versions don't.
  Random averages then vary too little, so lucky results look too unusual.
- **Why the bootstrap doesn't fix it:** its intended rate is 5%. A market lucky enough
  to pass the 1% random test usually passes the bootstrap too. It stopped only 1 of the
  18 clustered markets that passed the random test. **The random test needs to be right
  by itself.**

H1 and H3 combined had 17 of 800 clustered markets pass both tests (about 8 expected).
I combined them after seeing the results, so this is a clue, not a planned test.

## The new method (H1 and H3)

**The idea:** move each group of trades together. Every trade in a group moves by the
same amount of time, so the gaps between them stay the same.

### Making groups

1. Sort the strategy's test trades by signal time, then by coin name. Use the signal
   time, not the entry time.
2. The first trade without a group starts a new one. Add every later trade whose signal
   is **less than 24 hours after the first trade's signal**, in the same test period.
   Don't extend the 24 hours when a trade is added.
3. Long and short trades can share a group. Each keeps its own direction. Groups never
   cross test periods, and every trade is in exactly one group.

Only signal times, coin names and test periods decide the groups, never results.
A trade with no others nearby is a group of one and has the **same possible times as
now**.

### Possible shifts

1. List each trade's possible times **with the current rules**: same coin, test period,
   direction and regime, all entry and cost rules, the same equity, stop and exits, and
   the same last entry limit. Portfolio limits still don't apply.
2. A shift is a whole number of 4-hour steps, forward or back. It's possible only if
   **every trade in the group** lands on one of its own possible times. Missing data
   still makes a time impossible. Times don't wrap around.
3. The real times (a shift of 0) stay in the list, which is cautious. A shift of 0 must
   reproduce **every** real trade exactly, or the code stops.
4. With fewer than **30 possible shifts**, allow any permitted regime for every trade in
   that group and make the list again. With fewer than 30 after that, **the strategy
   fails both tests**, as now. Never split a group, drop a trade or shorten the 24 hours
   to avoid this.

### Random draws and tests

1. Number the groups in time order, starting at 0. For each group, draw 1,000 possible
   shifts, with replacement and equal chances, from a generator with the seed
   `[seed, group number]`. The base seed is unchanged.
2. Simulation number s uses draw s for **every trade in the group**. Groups are drawn
   separately. Every simulation still has exactly the same trades in number, coin,
   direction and test period.
3. The random test still compares average net R, using
   `p = (1 + simulations that are at least as good) / 1,001`, and needs **p ≤ 0.01**.
4. The bootstrap still uses each trade's R minus the average R of its own 1,000 draws,
   grouped by its real entry day. The 28-day blocks, 10,000 resamples, 1% limit on empty
   resamples and **5th percentile above 0** don't change.

### What the report would add

The number of groups, trades per group (average and largest), trades in groups of two or
more, fewest possible shifts, groups that needed any permitted regime and groups that
couldn't be matched. These replace the old per-trade counts. If any group can't be
matched, the report must say why the strategy failed.

### Limits of this method

- **Longer patterns:** trades more than 24 hours apart can still share a market move
  while both are open. H1 can hold for up to 72 hours and H3 for 20 days. Nearby trades
  can also fall on either side of a group's 24-hour limit. The waves case tests this.
- **Too few possible shifts:** every trade must fit at once, so large or mixed groups may
  have fewer than 30. A strategy with a real edge could then fail. **Don't count real
  groups or shifts beforehand**, because that would mean looking at real signals before
  the logged run.
- **Similar shifts:** shifts close together can give similar trades, so 30 shifts
  aren't 30 independent results. The limit of 30 stays the same.
- **Regimes:** made-up markets have one regime, with every coin always allowed. The
  calibration doesn't test regime matching or changes to coin lists.
- **One fixed variant:** it still doesn't test choosing variants.

## Other methods considered

| Method | Why it's not recommended |
|---|---|
| A stricter p-value or bootstrap limit | It wouldn't fix the comparison. **The user has also said that the pass limits must not change.** |
| Group only trades with the same signal time | It's simpler, but signals 4 hours apart would still be drawn separately. |
| Group trades that are open at the same time | With H3's 20-day limit, one group could cover most of a 3-month test. There would be too few shifts. |
| Move every trade in a test period together | It keeps the whole pattern, but matching every coin's regime and entry rules would rarely be possible. |

## Calibration checks

**These are fixed before any rerun.** They use only made-up prices, 400 markets per case
and 999 random runs. Every H1/H3 case must run with the new method, including the cases
that passed before.

### Cases

| Case | Signals | Status |
|---|---|---|
| H1 and H3 **separate** | Each coin has its own times | Same as before |
| H1 and H3 **clustered** | 2-3 coins get the same signal at the same time | Same as before |
| H1 and H3 **nearby** | 2-3 coins get the same direction at nearby times | New |
| H1 and H3 **waves** | Three clusters in the same direction, spread over several days | New |

Run the eight cases in this order: H1 separate, clustered, nearby, waves, then H3 in
the same order. All eight use the same market code, costs and fixed variants as before.

**New cases:**
- **Nearby:** pick events, directions and 2-3 coins as in the clustered case, with 90
  events for H1 and 60 for H3. Delay each coin's signal separately by 0-5 steps of 4
  hours, with equal chances. Choose event times only from the closes used by the other
  cases that have at least 5 later closes.
- **Waves:** use 30 waves for H1 and 20 for H3, so there are 90 and 60 clusters, as
  before. Each wave has one direction and three clusters. Each cluster has 2-3 coins
  with the same signal time. The second and third clusters each come 6-18 steps of 4
  hours (24-72 hours) after the one before, with equal chances. Choose start times, with
  no repeats, only from the same closes that have at least 36 later closes.
- **Repeated signals:** if one coin gets two signals at the same time, keep the later
  wave or event in the order they were made. The normal engine and portfolio limits
  still apply.

### Seeds: no choosing a lucky run

- **Old cases:** use **exactly the same** market numbers (0-399), price and signal seeds
  and order of random calls, so the markets and real trades are the same as before.
  Before the new tests run, each market's trades must match the old code's trades
  exactly. That's a code check, not a new calibration run.
- **Random draws:** these must change because the method draws one shift per group. Their
  seeds are fixed above, with the market number as the base seed, as before.
- **New cases:** use market numbers 0-399 and a generator with the seed
  `[market number, 3, strategy, case]`. Strategy is 0 for H1 and 1 for H3, and case is 0
  for nearby and 1 for waves. Make prices and markets first, in the same order as the
  old cases. Then, for each event or wave in order, draw its direction, followed by its
  coins and delays (or its gaps and then each cluster's coins). Draw all event or start
  times together before that.
- **One full run only.** Never try other seeds, market counts or settings after seeing
  a result. If it's interrupted by a restart or crash, run the same code again with the
  same seeds, and record that this happened. If the code has a bug, stop and ask first.

The old markets' results are already known, so passing on them is **weaker evidence**
than passing on the new cases. Both must pass. The old failed result stays in the notes
and report, whatever happens next.

### Stop rule

Use the same exact one-sided binomial test as before: stop if p < 0.05. Markets that
can't be tested count as not passing.

| Check | Where | Intended rate | Stop at |
|---|---|---|---|
| Random test | Each of the 8 cases | 1% | **9 of 400** |
| Bootstrap | Each of the 8 cases | 5% | **28 of 400** |
| Both together | Each of the 8 cases | 1% | **9 of 400** |
| Random test | H1 + H3, for each of the 4 types | 1% | **14 of 800** |
| Bootstrap | H1 + H3, for each of the 4 types | 5% | **51 of 800** |
| Both together | H1 + H3, for each of the 4 types | 1% | **14 of 800** |
| **Markets not tested** | Each of the 8 cases | None | **5 of 400** (more than 1%) |

- The per-case pass limits are the same as before. Checking the random test in clustered
  cases, the combined checks and the untested limit are all **stricter**. The untested
  limit stops a method from looking safe just because it often can't run. It isn't a
  binomial test.
- The **first run's** clustered result for both tests together (17 of 800) would have
  failed the new combined check.
- **If any check reaches its limit, stop and ask the user.** Don't use real data, change
  the method or explain the result away. Finish all eight cases first so the decision
  can use all the results. More checks mean more false alarms, and that's accepted.
- **All eight cases and the final result are needed.** A crash, missing case or
  interrupted run isn't a pass.
- **Passing doesn't prove the rate is right.** With 400 markets, if the true rate were
  2%, a 1% check would stop the run only about 41% of the time. With 800 combined
  markets, it would be about 73%. That's if each market's result is independent.

### H2

**The first calibration's H2a and H2b results still count only if:**
- H2b finished and neither case triggered the stop rule.
- The code they use hasn't changed. This includes `rotation_study.py`, `rotation.py`,
  `relative_strength.py`, `resampling.py`, the shared market and cost code, the settings,
  and H2's part of the calibration script. Check this against commit `0057c8c`, which
  was used for the first run.

If either condition isn't met, stop and ask before using real data. If the code changed,
both H2 cases must also run again with the same seeds and limits, after approval.

## Tests to write before the rerun

Use only made-up data and write these before running the calibration:

- **Groups:** the same time, gaps of 20 and 24 hours (24 starts a new group), no
  extending the 24 hours, test period edges, long and short trades together, repeated
  coins, and the same groups whatever order the trades are given in.
- **No result used:** changing trades' R values must not change the groups.
- **Shifts:** hand-checked lists, every trade possible at once, gaps kept exactly,
  limits at both ends of the test period, the last entry limit, missing closes, blocked
  longs and coins not in the list.
- **Regimes:** exactly 29 and 30 shifts, the wider search for the whole group, and the
  strategy failing if there are still too few. No trade is ever dropped.
- **Draws:** every trade in a group uses the same shift in each simulation, different
  groups are drawn separately, and the same seed gives the same result. Trade counts
  match in **every** simulation.
- **Own trades:** a shift of 0 must match every real trade exactly. If one is changed,
  the code must stop.
- **Groups of one:** the possible times, R values and random numbers must match the old
  method when every group has one trade and the trades are in the same order.
- **Spread:** in a hand-made example where two coins move the same way, grouped random
  averages must vary more than averages drawn separately.
- **A made-up edge must still be found**, and a result driven by one cluster must not
  pass the bootstrap.
- **Calibration:** old markets and trades are unchanged, new signals follow the rules
  above, and every stop limit is tested at the limit and one below it. Also test the
  combined checks, untested markets and missing cases.
- **Report and command:** the new counts, groups that can't be matched, and both plan
  checks below.

## Steps, once the user says to start

1. **Done:** the user's decisions are recorded here and committed by themselves, before
   any code changes. The draft is in Git history (`3855951`).
2. Change only `matched.py` and the code that uses its results: logged runs, the report,
   the command's plan check, the calibration script and tests. Look for anything else
   that uses them before starting. If other rule code needs to change, stop and ask.
3. The command must check the hash and last commit of **both** the original plan and the
   approved version of this document. The first one's values must stay the same.
4. Run the targeted tests, review the code and commit it. **Freeze the code**, then run
   the eight calibration cases **once**. On the first run, the four H1/H3 cases took
   72-102 minutes each, so eight could take **about 12 hours**. Grouping may change that.
5. Save every result in the progress notes, pass or fail, and commit them. **If a limit is
   reached, stop and ask.**
6. If everything passes, run the full test suite with the database. Only the 3 optional
   live tests may be skipped, and every round 1 hash must still match. If the code has to
   change after calibration, stop and ask whether to run it again.
7. **STOP and show the user the calibration and full test results. The real-data run
   stays on hold until the user approves it.** The earlier approval depended on passing
   the first calibration, so it doesn't cover this new method.
8. If the user approves, run H1 and H3 on real development data once, under the original
   plan's rules. Then **STOP for review**. The holdout stays locked, paper trading still
   needs its own approved plan, and nothing gets pushed.
