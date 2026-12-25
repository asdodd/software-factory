# To-dos: React to news in seconds, at a low cost per person

- Ticket: [software-factory-145: React to news in seconds, at a low cost per person](https://github.com/asdodd/software-factory/issues/145)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-145](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-145)
- Written: 2026-12-25

## Measure the factory on the shared Linux machine

**What to do:** Turn on `factory-watch.service` there, then run `python3 -m factory.measure`.

**Why it matters:** Several people share that machine, and the idle cost was measured only on a Mac.

**Why not in the ticket:** It needs that machine.

**Where:** factory/measure.py

**Done when:** The numbers for an idle factory there are in the design notes, and `max_agents` advice agrees with them.

**Kind:** check

## Measure a quick look on GitLab, Jira and Bitbucket

**What to do:** Count the requests of an idle hour on each. Also check that a review comment changes the time each one reports as updated.

**Why it matters:** If a comment doesn't change that time, the factory sees it only at its next full look.

**Why not in the ticket:** It needs a real service, which its simulator tests stand in for.

**Where:** factory/remote.py, factory/gitlab.py, factory/jira.py, factory/bitbucket.py

**Done when:** For each service the count is known, and a review comment was noticed at the next quick look.

**Kind:** check

## Watch an hour with a real rate limit

**What to do:** Look at what the factory does from the moment a service says to wait until it goes on.

**Why it matters:** The wait has only been tested with made-up answers.

**Why not in the ticket:** It needs a real service, which its simulator tests stand in for.

**Where:** factory/remote.py

**Done when:** No call went out during a real wait, and the board said why.

**Kind:** check
