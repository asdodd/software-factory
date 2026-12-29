# To-dos: Flaky card check in the ranking browser check

- Ticket: [software-factory-384: Flaky card check in the ranking browser check](https://github.com/asdodd/software-factory/issues/384)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-384](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-384)
- Written: 2026-12-29

## The last card check in ranking.mjs fails some runs

**What to do:** In tests/browser/extra/ranking.mjs, the check that each card with an MR names a model fails in some runs, also without this change.

**Why it matters:** A check that fails at random hides real failures.

**Why not in the ticket:** It was flaky before this ticket and is not about the ranking boxes.

**Where:** tests/browser/extra/ranking.mjs

**Done when:** The check passes ten runs in a row.

**Kind:** check
