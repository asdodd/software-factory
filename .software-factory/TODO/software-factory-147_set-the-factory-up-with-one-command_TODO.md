# To-dos: Set the factory up with one command

- Ticket: [software-factory-147: Set the factory up with one command](https://github.com/asdodd/software-factory/issues/147)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-147](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-147)
- Written: 2026-12-25

## Try setup on Linux with Jira, GitLab and Bitbucket

**What to do:** Run `python3 -m factory setup` on the shared machine with those tools.

**Why it matters:** It has only been run on a Mac with GitHub.

**Why not in the ticket:** It needs a real service, which its simulator tests stand in for.

**Where:** factory/setup.py

**Done when:** A new `factory.toml` from setup starts the factory there with no issues.

**Kind:** check

## Setup drops settings when the tools change

**What to do:** Keep `token_env` and the other `[tickets]` keys, or say which are dropped, when a person picks another tool.

**Why it matters:** A person who changes tools loses settings without being told.

**Why not in the ticket:** It showed up in the review of the finished ticket.

**Where:** factory/setup.py

**Done when:** A test changes the tools and still finds the old keys, or finds them named in what setup prints.

**Kind:** bug
