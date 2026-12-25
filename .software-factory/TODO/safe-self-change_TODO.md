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

## Limit what the factory may propose about itself

**What to do:** Limit what it may propose about itself: the guard, the gates, the merge rules and its own test cases change only when a person asks, checked by a gate and not only by the text in `AGENTS.md`.

**Why it matters:** Only the text of AGENTS.md holds it back today.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/gates.py, AGENTS.md

**Done when:** A gate fails on a change to the guard, gates, merge rules or cases that no person asked for.

**Kind:** idea
