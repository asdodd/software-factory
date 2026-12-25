# To-dos: Check that the guard works, and say so when it doesn't

- Ticket: [software-factory-142: Check that the guard works, and say so when it doesn't](https://github.com/asdodd/software-factory/issues/142)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-142](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-142)
- Written: 2026-12-25

## The comments gate rejects GitHub ticket numbers

**What to do:** Accept `#142` next to keys such as `ABC-12` where a comment has to name its ticket.

**Why it matters:** On GitHub a comment that names its ticket the usual way is refused.

**Why not in the ticket:** The gates change only when a ticket asks for it.

**Where:** factory/comments.py

**Done when:** A comment naming `#142` passes, and one naming nothing still fails.

**Kind:** bug
