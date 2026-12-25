# To-dos: Check that the guard works, and say so when it doesn't

- Ticket: [software-factory-142: Check that the guard works, and say so when it doesn't](https://github.com/asdodd/software-factory/issues/142)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-142](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-142)
- Written: 2026-12-25

## Test the guard on more than an email's marking

**What to do:** Add cases to the startup check for the other places a marking can be, such as a document's header or properties.

**Why it matters:** The check that the guard works tries one kind of file, so another kind could stop being caught unnoticed.

**Why not in the ticket:** The ticket asked for one end-to-end check.

**Where:** The guard's startup check in factory/

**Done when:** Each kind of marking the guard reads has a case that is blocked.

**Kind:** check

## Notice when hooks are switched off in another settings file

**What to do:** Have the startup check also look for a setting that turns all hooks off, in each settings file the agent's program reads.

**Why it matters:** With hooks off the guard never runs, and the check doesn't say so.

**Why not in the ticket:** The ticket looked only at the kit's own settings.

**Where:** The guard's startup check in factory/

**Done when:** With hooks switched off in any of those files, the board shows an issue.

**Kind:** bug

## The comments gate rejects GitHub ticket numbers

**What to do:** Accept `#142` next to keys such as `ABC-12` where a comment has to name its ticket.

**Why it matters:** On GitHub a comment that names its ticket the usual way is refused.

**Why not in the ticket:** The gates change only when a ticket asks for it.

**Where:** factory/comments.py

**Done when:** A comment naming `#142` passes, and one naming nothing still fails.

**Kind:** bug
