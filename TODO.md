# Todo

Work we know about and haven't done. Take an item out when it is done, or when
we decide against it. Design questions are in `docs/design.md`, "Still open".

## Before relying on it

- [ ] Try the Jira, GitLab and Bitbucket adapters against real servers. They
  have only met stand-ins.
- [ ] Try writing to a real GitHub through the adapter: claiming, labels,
  comments and replies. Reading, and opening a pull request, have been tried.
- [ ] Set `[limits] command` to the provider's own command, so the board shows
  how many requests each model has left. Try the Claude API with a real Admin
  API key too: it has only met a stand-in.
- [ ] Mark the subcontractors' repos `MRs: branch only` in their profiles.

## Ideas to look into

- [ ] Show CI progress when a card is clicked: every CI run in progress, which
  repo it is for, the name of the step it is on, and that step's number out of
  the total ("portal: Run tests, step 4 of 9"). GitHub lists each job's steps.
  GitLab lists jobs and stages, not steps, so there it would be job x of y.

## Low priority

- [ ] Codex conversations on the board. `factory/latest.py` only reads the logs
  Claude Code keeps, so a Codex agent's messages and context are blank.
- [ ] Have the Agents light check that the agent's program is signed in, not
  only that it is installed.
- [ ] Bitbucket Cloud. Its API differs from Data Center, which is what
  `factory/bitbucket.py` talks to.

## Not planned

- Jira Cloud. It identifies people and searches differently from Jira Data
  Center, so it would need its own adapter.
- Linear and Azure DevOps.
- Priorities for GitHub and GitLab issues. A ticket whose priority isn't known
  goes last.
