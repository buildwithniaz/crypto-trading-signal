# Phase 2, round 2: run H2a and H2b first

**The user approved this on 1 December 2026. It was committed by itself, before any code
for it and before any round 2 strategy ran on real data.**

It changes only **which strategies run now**. The [approved plan](phase-2-round-2-plan.md)
file doesn't change, and all its other rules still apply.

## What runs

| Strategy | Variants | Now | Why |
|---|---|---|---|
| H2a | 4 | **Run once** | It passed calibration: 0 of 400 no-edge markets passed both tests (stop at 9) |
| H2b | 4 | **Run once** | It passed calibration: 2 of 400 markets passed both tests (stop at 9) |
| H1 | 8 | **Not run** | It uses the same random test as H3. 8 of 400 clustered markets passed both tests, 1 below the limit |
| H3 | 4 | **Not run** | 9 of 400 clustered markets passed both tests, which reached the limit |

- **Why H2 can run:** its random test compares whole portfolios. It doesn't use the
  matching method that had problems for H1 and H3. Passing calibration doesn't prove that
  H2's test is perfect. The full results are in the
  [progress notes](phase-2-progress.md).
- **H1 and H3** wait for the
  [grouped random comparison](phase-2-round-2-grouped-matching-draft.md). Its decisions
  were approved and committed first (`8800b9f`), so H2's results can't affect them. They
  must not be used to change it.
- **The run must not calculate any H1 or H3 signals.** The original command would have
  calculated them while loading the data, even without running those strategies.

## What doesn't change

- **Everything H2 uses:** its rules, variants, coins, periods, settings, costs,
  statistics, seeds, 1,000 random portfolios and pass rules.
- **Pass limits still allow for four strategies.** Running only two now doesn't make them
  easier. H2 still needs **p ≤ 0.01 after all costs, and also before fees and slippage**,
  as well as every other rule.
- **Trial count:** it starts at **176** and should end at **184**. H1 and H3 would later
  bring it to 196.
- **Baselines:** both buy-and-hold results must match the corrected round 1 results
  exactly before H2 starts.
- **The holdout stays locked.** Even if H2 passes, it doesn't go to the holdout or paper
  trading without the user's separate approval. There are **no real-money signals until
  paper trading passes**.

## Code changes

Only the command (`cli.py` and `round2_run.py`), the reports (`round2_report.py` and
`report.py`) and their tests can change:

- **Command:** it always runs H2a then H2b. There's no setting to choose strategies. It
  checks this note's hash and last commit, as well as the plan's, and saves both in the
  trial log. The checks for uncommitted code, a starting count of 176, earlier round 2
  runs and exact baselines don't change. **Running H1 or H3 later needs another approved
  change.**
- **Reports:** the shared report code can't write a report without H1 or H3, so it would
  have crashed after the run. Allow this if the period is given. **Reports with trade
  strategies must not change.** This one must say that H1 and H3 weren't run, and why. It
  must not show empty H1 or H3 results.

**Before the real run:** compare the code and settings with `0057c8c`, which was used for
calibration. Only the four code files above can be different. The calibration script must
be unchanged, and nothing it loads can have changed. **If anything else is different, stop
and ask the user.**

## Run order

1. Commit this note by itself.
2. Change the code and tests. Run the whole command on made-up data. Make sure it doesn't
   calculate H1 or H3 signals, and that H2's results are the same as when those signals
   are calculated.
3. Run the full test suite with the database. Only the 3 optional live tests may be
   skipped, and every round 1 hash must still match. **If anything fails or is skipped
   unexpectedly, stop before using real data.** Don't change test limits to make it pass.
4. Commit the code, repeat the comparison with `0057c8c`, and run
   `signalbot develop-round-2` **once**. Every run is logged before it starts.
5. Commit the log, plus the report and charts if they exist, **even if the run fails**. If
   there's a failure, bug or baseline mismatch, stop and explain it. **Don't fix it and
   run again without the user's approval.**
6. Check the report against the log, update the progress notes and **STOP for the user's
   review**, whether or not anything passes. Don't push.
