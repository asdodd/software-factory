# To-dos: The recurring browser check under load

- Ticket: [software-factory-365: The recurring browser check under load](https://github.com/asdodd/software-factory/issues/365)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/recur-lessons-102aa3](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Frecur-lessons-102aa3)
- Written: 2026-12-29

## Make the recurring check pass on a busy computer

**What to do:** Find which waits in the check depend on timing, and make them wait for a condition. Allow a slow computer more than the 90 seconds a check gets.

**Why it matters:** At load 40 it failed twice on a ticket branch and in 2 of 3 runs on an unchanged main, with a different assertion each time. Telling that apart from a real failure cost three more runs.

**Why not in the ticket:** The ticket didn't change this page or its check.

**Where:** tests/browser/recurring.mjs, tests/browser/page.mjs

**Done when:** node tests/browser/run.mjs recurring passes three times in a row while the unit suite runs.

**Kind:** check
