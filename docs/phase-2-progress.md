# Phase 2 progress

Read this first when resuming, then the approved plan in
[phase-2-plan.md](phase-2-plan.md). The branch is `feat/phase-2-scanner-backtester`.

## Rules that are easy to miss

- **Ask before:** the 15m archive download, and opening the holdout
  (2026-09-01 to 2026-11-29). Neither is approved yet.
- Don't calculate strategy returns on real data until past watchlists are ready
  (step 8). Use made-up data for performance checks.
- After each step, run `uv run pytest` with the database running. Database tests
  must not be skipped. Then update this file and commit.

## Status

| Step | Status |
|---|---|
| 0. Branch, approval and starting tests | Done: 291 tests passed, 0 skipped (3 opt-in live tests not run) |
| 1. OI access, live check and enforcement tests | **Next** |
| 2. Features, readers, holdout guard and look-ahead tests | Not started |
| 3. Regime filter | Not started |
| 4. Setup A, end to end | Not started |
| 5. Backtester and costs | Not started |
| 6. Metrics, trial log and report, including trades per week | Not started |
| 7. Setups B and C | Not started |
| 8. Past watchlists: daily data, **checkpoint**, then 15m data | Not started |
| 9. Walk-forward, baselines and development report | Not started |
| 10. Review, then the holdout if approved | Not started |

## Open issues

- None yet. Known data limits are in the plan and the data-quality report.
