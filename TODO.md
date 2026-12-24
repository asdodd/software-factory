# Todo

Work we know about and haven't done. Take an item out when it is done, or when
we decide against it. Design questions are in `docs/design.md`, "Still open".

## Before relying on it

- [ ] Try the Jira, GitLab and Bitbucket adapters against real servers. They
  have only met stand-ins.
- [ ] Try the rest of the GitHub adapter for real: replying in a thread, and
  `factory.tool` where `gh` isn't installed. Claiming, labels, comments, CI
  and conflicts worked in the test runs.
- [ ] Try with real agents: one ticket that changes two repos, and conflicts that
  are handed out one at a time.
- [ ] Make the first setup easy: one command that asks for what `factory.toml` needs,
  writes it, and checks the connections. Today a person copies the example.
- [ ] Set `[limits] command` to the provider's own command, so the board shows
  how many requests each model has left. Try the Claude API with a real Admin
  API key too: it has only met a stand-in.
- [ ] Mark the subcontractors' repos `MRs: branch only` in their profiles.
- [ ] Check that the guard runs for the agents the factory starts, with a marked
  test file. A guard that says nothing leaves no trace in their transcripts.

## Found in the test runs

- [ ] In the clean-up step, give full absolute paths, and the name of the computer
  they are on: the factory may run on several. That goes for the card's own
  list (branch, clones, ticket folder) and the points the agent writes.
- [ ] A card can say "Every MR is merged. Close the ticket" for about a minute
  when it isn't so: right after a retro opened its kit MR, or when the ticket
  couldn't be read in that pass.
- [ ] Make the board and the factory react faster still. A pass runs every minute and a
  ticket is polled every two, so news can take about three minutes to reach
  an agent. Measure where the time goes in a real run first.
- [ ] "Ready for a person to review and merge" is posted on the ticket again after each
  conflict or CI run: five times on one ticket. Post it once, or edit the first one.
- [ ] A halted card says "its repo reports is halted", which reads like the agent's words.
  Say that a person halted the repo, and how to resume it.
- [ ] A merged ticket's `ai/` branch stays on the code host. Delete it, or list it
  with a command to do so.
- [ ] Closing a Mac's lid pauses the factory, and nothing says so. Show on the board
  that it was asleep, and for how long.
- [ ] On a Mac, agents use `gh`. Without it, `factory.tool` has no token there,
  because `factory.local` gives agents none.
- [ ] The guard blocks commands that only name a folder and read nothing in it, such
  as `cd ~/folder` or a path inside a text.
- [ ] Screenshots can't be checked by the guard until `tesseract` is installed. Have
  the setup check say so.

## Use everything without a mouse

Start with the dashboard, then the other pages.

- [ ] Clicking the ticket that is already selected keeps it selected. Escape, or
  selecting another ticket, unselects it.
- [ ] The arrow keys move between tickets: up and down in a column, left and
  right between columns.
- [ ] Selecting a ticket puts the cursor in its text box, ready to type. A click does
  that already; selecting with the keys has to do it too. The
  arrow keys then have to do both jobs: move between tickets while the box is
  empty, and move in the text once something is typed.
- [ ] Hot keys for a ticket's buttons, shown on the buttons. They have to work while
  the cursor is in the text box, so they need a modifier key.
- [ ] Everything else on the dashboard: the filter, Halt All Tickets, the sidebar, the
  full-context panel, and the popups, which only close with their X today.
- [ ] Then the other pages: claiming in Up Next, sorting the tables, Factory Issues.
- [ ] A list of the hot keys, opened with a key.

## Ideas to look into

- [ ] First, before building any of these: check each against what the factory is for,
  turning ready tickets into MRs that a person reviews. Decide whether it belongs
  here, in a tool of its own, or nowhere, so that one tool doesn't do too much. The two
  sidebar tabs below reach furthest: one follows other people's work, the
  other starts work without a ticket.
- [ ] A tab in the board's sidebar for what other people are up to, from their
  Jira tickets, GitLab or GitHub MRs, and so on.
- [ ] A tab in the board's sidebar for recurring tasks: work that gains from an AI
  looking at it regularly without much input from people, such as codebase
  maintenance and research on new ideas for the codebase.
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
- Following a change after it is merged: watching its deployment, or reopening its
  ticket. A new problem gets a new ticket.
- Alerts, usage per ticket, and tickets that block other tickets.
- Its own model setting for the clean-up run. It uses the builder's session.
- Guessing what is left of a model's limits, or asking a model for it.
- Making `[code.projects]` optional, or a default owner for repos.
- A second copy of the kit to run the factory from.
- Priorities for GitHub and GitLab issues. A ticket whose priority isn't known
  goes last.
