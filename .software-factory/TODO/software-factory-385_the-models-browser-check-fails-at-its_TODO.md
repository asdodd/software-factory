# To-dos: The models browser check fails at its card check

- Ticket: [software-factory-385: The models browser check fails at its card check](https://github.com/asdodd/software-factory/issues/385)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-385](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-385)
- Written: 2026-12-29

## extra/ranking fails on the cards' models

**What to do:** tests/browser/extra/ranking.mjs can fail at 'so does each card with an MR, before any agent has run'.

**Why it matters:** A check that fails for no reason hides real failures.

**Why not in the ticket:** It fails without the change of software-factory-385 too and is about another page.

**Where:** tests/browser/extra/ranking.mjs

**Done when:** node tests/browser/run.mjs ranking passes three times in a row.

**Kind:** check
