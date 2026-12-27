# To-dos: A review run's git rules match any words before the subcommand

- Ticket: [software-factory-339: A review run's git rules match any words before the subcommand](https://github.com/asdodd/software-factory/issues/339)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-339](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-339)
- Written: 2026-12-27

## Limit a reviewer's git -C rules to the ticket's clones

**What to do:** The `-C *` in `review_only` matches any text, so a crafted command such as `git -C <path> tag -f status` fits the rule for `status`.

**Why it matters:** A review run may change nothing. Today only the list of denied commands and the after-run comparison of the clones guard that.

**Why not in the ticket:** The same pattern was there for diff, log and show before. Exact rules per clone could refuse a form the reviewer needs, and no real review can run to check it.

**Where:** factory/config.py `review_only`, factory/agent.py `for_role`

**Done when:** A test shows that a write command with `status` or `diff` after it is refused.

**Kind:** bug
