# To-dos: Show CI progress when a card is clicked

- Ticket: [software-factory-98: Show CI progress when a card is clicked](https://github.com/asdodd/software-factory/issues/98)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-98](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-98)
- Written: 2026-12-25

## Look at the CI lines with real GitLab

**What to do:** Watch a pipeline on the board, for its `job x of y` line, and see that the line goes when CI ends.

**Why it matters:** The lines may stay after CI has ended, and GitLab's have only met recorded answers.

**Why not in the ticket:** It needs a real service, which its simulator tests stand in for.

**Where:** factory/ci.py, factory/gitlab.py

**Done when:** The line counts the jobs while they run and is gone at the next look after the end.

**Kind:** check
