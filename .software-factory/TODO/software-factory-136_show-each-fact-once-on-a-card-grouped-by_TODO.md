# To-dos: Show each fact once on a card, grouped by repo and MR, with the stages done, on and next

- Ticket: [software-factory-136: Show each fact once on a card, grouped by repo and MR, with the stages done, on and next](https://github.com/asdodd/software-factory/issues/136)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-136](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-136)
- Written: 2026-12-25

## Give each browser check a time limit

**What to do:** Stop a check in `run.mjs` that runs far longer than it should, and report it as failed.

**Why it matters:** `finished.mjs` once hung for 9 minutes, and nothing said so.

**Why not in the ticket:** The hang came up in testing, and its cause was fixed.

**Where:** tests/browser/run.mjs

**Done when:** A check that never ends fails by itself, with its name.

**Kind:** debt
