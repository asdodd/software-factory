# To-dos: Say when a review was not posted

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/exp-projects-new-ticket-race](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fexp-projects-new-ticket-race)
- Written: 2026-12-27

## Say when a review was not posted

**What to do:** When a review ends with a verdict but could not post it, say so on the board and on the ticket.

**Why it matters:** The review of MR 323 approved it, but the guard blocked the comment. The board said "Ready for a person to review and merge", and nothing on the MR showed that a review had been done.

**Why not in the ticket:** It came up while the overnight tickets were being merged.

**Where:** factory/agent.py, `_settle`, and `read_verdict` for a new line in REVIEW.md such as `Posted: no`

**Done when:** A simulated review that can't post leaves a card that says so and names the MR.

**Kind:** bug
