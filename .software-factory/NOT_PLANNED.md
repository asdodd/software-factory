# Not planned

What we decided against, and why, so that nobody proposes it again.

- A tab in the board's sidebar for what other people are up to, from their Jira tickets, GitLab or GitHub
  MRs, and so on. It wouldn't help turn a ticket into a reviewed MR, and those tools already show it (ticket 99).
  Nor a warning when someone else's open MR touches the same files: a real conflict is found anyway.
- Jira Cloud. It identifies people and searches differently from Jira Data
  Center, so it would need its own adapter.
- Linear and Azure DevOps.
- Following a change after it is merged: watching its deployment, or reopening its
  ticket. A new problem gets a new ticket.
- Alerts, and usage per ticket. The Environments page shows what is wrong to whoever looks at it, and tells
  nobody by itself.
- Its own model setting for the clean-up run. It uses the builder's session.
- Guessing what is left of a model's limits, or asking a model for it.
- Making `[code.projects]` optional, or a default owner for repos.
- A second copy of the kit to run the factory from.
- Priorities for GitHub and GitLab issues. A ticket whose priority isn't known
  goes last.
- Showing on the board that agents are offline when the internet drops. The first load test's
  outage came from one bad connection, and the agents went on by themselves after about 3 minutes.
- Putting the cursor in a ticket's text box when the ticket is selected. The hot keys are single
  letters, so the box has a key of its own, `M`.
