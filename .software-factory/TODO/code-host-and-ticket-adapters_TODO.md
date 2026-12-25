# To-dos: Code host and ticket adapters

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## Try the Jira, GitLab and Bitbucket adapters for real

**What to do:** Try the Jira, GitLab and Bitbucket adapters against real servers. They have only met stand-ins.

**Why it matters:** Stand-ins can't show where a real server differs.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/jira.py, factory/gitlab.py, factory/bitbucket.py, and the MR search links in factory/todo.py

**Done when:** Each has claimed, commented, read CI and found an MR on a real server, and a to-do file's GitLab MR link found its MR after the branch was deleted. Bitbucket has no link yet: add one if a real server has it.

**Kind:** check

## Try the rest of the GitHub adapter for real

**What to do:** Try the rest of the GitHub adapter for real: replying in a thread, and `factory.tool` where `gh` isn't installed. Claiming, labels, comments, CI and conflicts worked in the test runs.

**Why it matters:** Replying in a thread and working without gh have not been seen to work.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/github.py, factory/tool.py

**Done when:** Both were done against GitHub.

**Kind:** check

## Bitbucket Cloud

**What to do:** Bitbucket Cloud. Its API differs from Data Center, which is what `factory/bitbucket.py` talks to.

**Why it matters:** A team on Bitbucket Cloud can't use the factory.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/bitbucket.py

**Done when:** An adapter for its API, or a decision not to build one.

**Kind:** idea

## Read the trackers' own blocking links

**What to do:** Read the trackers' own "is blocked by" links too. Today a ticket waits only for those that a `Waits for:` line in its text names.

**Why it matters:** A ticket blocked in the tracker is claimed anyway.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/tracker.py and the issue adapters

**Done when:** A ticket with an open blocker waits without a `Waits for:` line.

**Kind:** idea

## factory.tool has no token on a Mac

**What to do:** On a Mac, agents use `gh`. Without it, `factory.tool` has no token there, because `factory.local` gives agents none.

**Why it matters:** Without gh an agent there can't reach the code host.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/local.py, factory/tool.py

**Done when:** An agent on a Mac without gh reads a ticket with factory.tool.

**Kind:** bug
