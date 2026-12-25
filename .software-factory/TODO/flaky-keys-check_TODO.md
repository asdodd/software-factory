# To-dos: Flaky keys check

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## The keys browser check failed once

**What to do:** The `keys` browser check failed once on "the last ticket is scrolled into view". The simulator may have moved or grown a card between the last key and the look.

**Why it matters:** A test that fails by chance costs a second run.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** tests/browser/keys.mjs, factory/board_sim.py

**Done when:** It waits for the card to settle before looking.

**Kind:** bug
