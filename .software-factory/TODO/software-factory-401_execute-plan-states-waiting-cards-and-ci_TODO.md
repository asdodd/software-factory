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

## A hand-drawn plan's CI ticket doesn't come before tickets already made

**What to do:** When Plan All Tickets suggests the CI ticket on a plan drawn by hand, it draws arrows only to tickets not made yet. A made ticket that is first in its repo can start before CI exists.

**Why it matters:** Its merge request has nothing to check it.

**Why not in the ticket:** A save keeps a made ticket's blockers as they are, so the arrow needs a write to the ticket tool and a change to how plans save.

**Where:** factory/plan_run.py (add_ci_suggestions), factory/plans.py (save, make)

**Done when:** A made ticket of a repo without CI that nobody has claimed waits for the CI ticket.

**Kind:** bug
