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
| 1. OI access, live check and enforcement tests | Done (details below) |
| 2. Features, readers, holdout guard and look-ahead tests | **Next** |
| 3. Regime filter | Not started |
| 4. Setup A, end to end | Not started |
| 5. Backtester and costs | Not started |
| 6. Metrics, trial log and report, including trades per week | Not started |
| 7. Setups B and C | Not started |
| 8. Past watchlists: daily data, **checkpoint**, then 15m data | Not started |
| 9. Walk-forward, baselines and development report | Not started |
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

## Open issues

- **OI loading is slow:** about 25 seconds for all 21 coins. Every load starts from
  the beginning, because starting later could change whether a coin is blocked.
  This is fine for backtests. Check it again for the live scanner (step 4).
- **OI and volume units:** they haven't been confirmed to count contracts the same
  way. The low block rate suggests they're comparable, but doesn't prove it.
- **Holdout guard:** it doesn't exist until step 2, so the readers don't refuse
  holdout dates yet.
- Known data limits are in the plan and the data-quality report.
