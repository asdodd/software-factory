# To-dos: Gates run a repo's lint

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/recur-lessons-fd6f97](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Frecur-lessons-fd6f97)
- Written: 2026-12-30

## Gates pass a change that CI's lint fails

**What to do:** Have factory.gates run the lint command the repo's profile names. Needs a ticket with "May change: gates".

**Why it matters:** Pushes passed gates and failed lint in CI, at the cost of red pipelines and extra wakes (software-factory-383, 396).

**Why not in the ticket:** A change to the gates needs a ticket that says so.

**Where:** factory/gates.py

**Done when:** Gates fail on a change that fails the profile's lint.

**Kind:** idea
