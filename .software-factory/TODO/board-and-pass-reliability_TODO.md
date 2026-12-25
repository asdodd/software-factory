# To-dos: Board and pass reliability

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## A card can ask to close a ticket that couldn't be read

**What to do:** The same when the ticket couldn't be read in that pass.

**Why it matters:** A person may close a ticket that isn't finished. The same fault after a retro's kit MR is fixed: the card said "Every MR is merged. Close the ticket" for about a minute when it wasn't so.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/supervisor.py, factory/board.py

**Done when:** A pass that can't read a ticket shows no such card, and a test covers it.

**Kind:** bug

## A question is posted after it was answered

**What to do:** A question is posted to the ticket seconds after the person already answered it on the board, when the answer arrives during a pass. It happened twice.

**Why it matters:** The ticket shows a question the person already answered.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/supervisor.py, factory/inbox.py

**Done when:** An answer that arrives during a pass stops the question, and a test covers it.

**Kind:** bug

## Check STATE.md's fields when a run ends

**What to do:** An agent wrote its state comment into `STATE.md`, so the factory couldn't see `Next: review`, and the ticket sat under Not Running for 14 minutes. Check the file's fields when a run ends, and have the agent fix them.

**Why it matters:** A ticket sat under Not Running for 14 minutes.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/agent.py

**Done when:** A run that leaves STATE.md without its fields is told to fix them.

**Kind:** bug
