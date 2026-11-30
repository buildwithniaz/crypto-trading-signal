# Contributing

Thanks for helping. This is a research project, so **correct and honest results
matter more than good-looking ones**. Bug reports, tests, docs and well-planned
research ideas are all welcome.

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems
privately, as described in [SECURITY.md](SECURITY.md).

## Rules that can't be broken

1. **Never place real orders**, and never add code that needs trade or withdrawal
   permission. Market data must come from public endpoints.
2. **Never commit secrets, market data or database dumps.** Use made-up data in tests.
3. **Use closed candles only.** A decision can't use anything that wasn't known at
   that time. New features and setups need look-ahead tests.
4. **Open interest:** use only verified readings, at least 15 minutes old, through
   `marketdata/oi.py`. Never use the raw archive.
5. **Don't open the holdout** (1 September to 29 November 2026), and don't add its
   data or work around its checks. Only the maintainer can approve opening it.
6. **Never edit or delete lines in `docs/phase-2-trials.jsonl`.** Failed runs stay too.
7. **Don't change generated reports.** Corrections go in a clearly marked note.
8. **Don't loosen a rule, test or cost after seeing results.**

## Research ideas

**Open an issue before writing any strategy code.** Say what you expect, why it
might work, the exact rules, how many variants you'll test, and what result would
prove it wrong.

Every variant is another chance to find something by luck. **176 rule variants have
already been tested on this data**, and new ones add to that number. Any change to
`marketdata`, `features`, `regime`, `setups`, `backtest` or `research`, even to a
comment, counts as new rules. Please mention these changes in your pull request.

**Don't run `signalbot develop` or `signalbot buy-and-hold` for a pull request.** They
add to the trial log and replace published reports.

## Setting up

Follow the [quickstart](README.md#quickstart). Then run all the tests with the
database on:

```
docker compose up -d --wait
uv run pytest
```

- The database tests create a separate temporary database, then delete it. They
  don't use your collected data.
- **No tests should be skipped.** If any are, the database probably isn't running.
- The full test suite can take 15 minutes or more. While you work, use
  `uv run pytest tests/unit/test_metrics.py`, for example.
- The live exchange tests don't run by default. `uv run pytest -m live` uses public
  exchange APIs.
- If `test_unchanged_results.py` fails, **find out why**. Don't just update the hashes.

## Pull requests

- Keep each pull request to one change, with a clear description.
- Use type hints, small modules and clear logging.
- Add a test that fails without your change.
- Explain anything you couldn't test.

By contributing, you agree that your work will use the [MIT License](LICENSE).
