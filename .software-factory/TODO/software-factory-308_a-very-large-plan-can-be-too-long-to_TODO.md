# To-dos: A very large plan can be too long to save on Linux

- Ticket: [software-factory-308: A very large plan can be too long to save on Linux](https://github.com/asdodd/software-factory/issues/308)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-308](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-308)
- Written: 2026-12-27

## Send a plan's save on standard input

**What to do:** Pass the board's `plan` request to the supervisor on standard input, not as one command argument.

**Why it matters:** Linux refuses a single argument over 128 KB. Diagrams make a plan's text longer, so a plan of roughly 70 or more tickets (an estimate) may stop saving there.

**Why not in the ticket:** It changes how the board calls the supervisor for every typed line, which this ticket does not ask for.

**Where:** `factory/board_input.py`, `execute` and `parse`

**Done when:** A test saves a plan whose request is over 128 KB.

**Kind:** bug
