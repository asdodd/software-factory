# To-dos: A new Jira ticket goes to the project's default assignee

- Ticket: [software-factory-350: A new Jira ticket goes to the project's default assignee](https://github.com/asdodd/software-factory/issues/350)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-350](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-350)
- Written: 2026-12-27

## Say what assignee a new Jira ticket should have

**What to do:** JiraIssues.create leaves the assignee to Jira, which on a real Jira 10.3 gave a new ticket to the project lead. The GitHub adapter leaves a new ticket unassigned.

**Why it matters:** If the assign that follows fails, the ticket stays with the lead, and a factory whose scope is its own person doesn't see it.

**Why not in the ticket:** new_ticket assigns the person right after create, so nothing breaks today. Unassigning needs a Jira that allows unassigned issues.

**Where:** factory/jira.py, JiraIssues.create

**Done when:** A new ticket is unassigned where Jira allows it, or the difference is written down as wanted.

**Kind:** debt
