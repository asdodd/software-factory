# To-dos: Safe self-change

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## Go back after an update that isn't healthy

**What to do:** Go back by itself to the version before when the factory doesn't come up healthy after an update.

**Why it matters:** A bad update leaves the factory down until a person acts.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/__main__.py, factory/loop.py

**Done when:** An update that doesn't come up healthy returns to the version before.

**Kind:** idea
