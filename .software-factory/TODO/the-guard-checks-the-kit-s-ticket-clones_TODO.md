# To-dos: The guard checks the kit's ticket clones

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/recur-lessons-fd6f97](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Frecur-lessons-fd6f97)
- Written: 2026-12-30

## Kit files are withheld in a ticket's clone

**What to do:** Find why a ticket's clone of the kit is not treated as the kit when the running factory is itself a worktree, and fix it with a test. Needs a ticket with "May change: guard".

**Why it matters:** The guard withheld four of the kit's own files and the clone's git history, against AGENTS.md (software-factory-381, 385). It decides by KIT, the folder of the running hooks.

**Why not in the ticket:** A change to the guard needs a ticket that says so.

**Where:** hooks/, the guard's KIT and needs_check

**Done when:** A run in such a clone can read the kit's files.

**Kind:** bug
