# To-dos: Two browser checks fail on the target

- Ticket: [software-factory-216: Two browser checks fail on the target](https://github.com/asdodd/software-factory/issues/216)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-216](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-216)
- Written: 2026-12-25

## The import-repos and settings browser checks fail

**What to do:** Find out why `node tests/browser/run.mjs extra/import-repos extra/settings` fails on ai/exp-todos, and fix the page or the checks.

**Why it matters:** A browser run can't pass, so a real break of these two pages would be missed.

**Why not in the ticket:** They fail the same way without this ticket's change, and it is about other pages.

**Where:** tests/browser/extra/

**Done when:** Both checks pass on a Mac, or say why they can't.

**Kind:** bug
