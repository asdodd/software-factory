# To-dos: Model limits and sign-in

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## Show each model's requests left

**What to do:** Set `[limits] command` to the provider's own command, so the board shows how many requests each model has left. Try the Claude API with a real Admin API key too: it has only met a stand-in.

**Why it matters:** The board can't show what is left until the command is set.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory.toml, factory/anthropic.py

**Done when:** The board shows each model's requests from a real Admin API key.

**Kind:** check

## Check that the agent's program is signed in

**What to do:** Have the Agents light check that the agent's program is signed in, not only that it is installed.

**Why it matters:** A signed-out program shows a green light and every run fails.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/check.py

**Done when:** The light names a program that is installed and not signed in.

**Kind:** idea
