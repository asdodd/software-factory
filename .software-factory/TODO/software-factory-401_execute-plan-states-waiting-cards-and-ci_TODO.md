# To-dos: Execute Plan: states, waiting cards and CI in plans

- Ticket: [software-factory-401: Execute Plan: states, waiting cards and CI in plans](https://github.com/asdodd/software-factory/issues/401)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-401](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-401)
- Written: 2026-12-29

## The check of the columns' color keys checks nothing

**What to do:** tests/browser/board.mjs looks for section[data-column] to check that each column's key has a different color for each entry. The page's columns have no such attribute, so the check passes on none. With it, Needs You would fail: Not reviewed again and Something's stuck are both red.

**Why it matters:** A check that looks at nothing can't find two states that look the same.

**Why not in the ticket:** The two red states were there before the ticket, and which of them changes color is a choice of its own.

**Where:** tests/browser/board.mjs, factory/board_page.py (makeColumn), factory/states.py

**Done when:** The check finds the four columns and passes.

**Kind:** check
