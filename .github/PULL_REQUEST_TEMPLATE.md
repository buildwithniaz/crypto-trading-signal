## What changed, and why?

<!-- Link the issue if there is one. -->

## How did you test it?

<!-- Include the number of tests that passed and were skipped, and anything you couldn't test. -->

## Checklist

- [ ] I ran `uv run pytest` with the database on, and no tests were skipped.
- [ ] I didn't add any secrets, market data, database dumps or personal details.
- [ ] I didn't add order placement, or anything that needs exchange keys.
- [ ] Decisions use only closed candles and data known at that time, and I added
      look-ahead tests where needed.
- [ ] I didn't use holdout data or work around its checks.
- [ ] I didn't change `docs/phase-2-trials.jsonl` or any generated report.
- [ ] I didn't loosen any rules, tests or costs after seeing results.

**Does this change `marketdata`, `features`, `regime`, `setups`, `backtest` or
`research`?** Any change there counts as new rules:

<!-- No, or explain why it's needed. -->
