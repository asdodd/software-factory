# Todo

Work we know about. Check an item off when it is done, and leave it here. Move one
we decide against to "Not planned", and say why. Design questions are in `docs/design.md`, "Still open".

## Before relying on it

- [ ] Try the Jira, GitLab and Bitbucket adapters against real servers. They
  have only met stand-ins.
- [ ] Try the rest of the GitHub adapter for real: replying in a thread, and
  `factory.tool` where `gh` isn't installed. Claiming, labels, comments, CI
  and conflicts worked in the test runs.
- [x] Try with real agents: one ticket that changes two repos, and conflicts that
  are handed out one at a time.
  Seen 2026-12-24: software-factory-144 changed both repos with one agent and one MR each, and conflicts came one at a time.
- [ ] Make the first setup easy: one command that asks for what `factory.toml` needs,
  writes it, and checks the connections. Today a person copies the example.
- [ ] Set `[limits] command` to the provider's own command, so the board shows
  how many requests each model has left. Try the Claude API with a real Admin
  API key too: it has only met a stand-in.
- [ ] Mark the subcontractors' repos `MRs: branch only` in their profiles.
- [x] Check that the guard runs for the agents the factory starts, with a marked
  test file. A guard that says nothing leaves no trace in their transcripts.

## Found in the test runs

- [x] In the clean-up step, give full absolute paths, and the name of the computer
  they are on: the factory may run on several. That goes for the card's own
  list (branch, clones, ticket folder) and the points the agent writes.
- [x] A card can say "Every MR is merged. Close the ticket" for about a minute
  when it isn't so, right after a retro opened its kit MR.
- [ ] The same when the ticket couldn't be read in that pass.
- [ ] Make the board and the factory react faster still. A pass runs every minute and a
  ticket is polled every two, so news can take about three minutes to reach
  an agent. Measure where the time goes in a real run first.
- [x] "Ready for a person to review and merge" is posted on the ticket again after each
  conflict or CI run: five times on one ticket. Post it once, or edit the first one.
- [x] A halted card says "its repo reports is halted", which reads like the agent's words.
  Say that a person halted the repo, and how to resume it.
- [x] A merged ticket's `ai/` branch stays on the code host. Delete it, or list it
  with a command to do so.
- [ ] Closing a Mac's lid pauses the factory, and nothing says so. Show on the board
  that it was asleep, and for how long.
- [ ] On a Mac, agents use `gh`. Without it, `factory.tool` has no token there,
  because `factory.local` gives agents none.
- [ ] The guard blocks commands that only name a folder and read nothing in it, such
  as `cd ~/folder` or a path inside a text.
- [ ] Screenshots can't be checked by the guard until `tesseract` is installed. Have
  the setup check say so.

## Found in the first load test

Four tickets at once, on 2026-12-23. Most costly first.

- [x] `test_another_programs_process_is_never_taken_for_its_own` kills its own parent. It
  fakes `os.kill` but not `os.killpg`, and `Local.pid` takes any program with `factory.` in
  its command for the factory's. Run by `factory.gates`, it kills the gates; run in a shell
  command that also names `factory.gates`, it kills that shell. All four work agents lost runs to it.
- [x] Four tests in `test_conversations` fail inside every factory run, because the runner sets
  `FACTORY_RUN`. Have the tests unset it. Agents ran the full suite again to find out why.
- [x] The full suite takes about 2.5 minutes, and the work agents' commands called for it about 35
  times. Make it faster (the test above waits 30 seconds for nothing), run its parts side
  by side, and have the profile say when to run all of it.
- [x] `factory.format` counts whole statements, so a small change in a long one is "big": 394 and
  485 lines on two tickets. The agent then has to ask, or skip it. Black also crashed once,
  on a quoted string inside an f-string in `factory/board_page.py`.
- [x] A message to a working agent waits until its run ends: 18 and 22 minutes in this test. Say
  so on the card and in the full context ("read when this run ends"), or deliver it sooner.
- [x] The full context isn't in time order. Unread messages always go last, and once read
  they get the time the agent woke, not the time they were sent.
- [x] Show the review agent's output, on the card and in the full context. Three of the four
  reviewers wrote nothing until they were done, so the board kept the builder's last message.
  Show what the agent is doing now, or have reviewers say it as they go.
- [x] A card's stage says "unknown" until an agent first writes `STATE.md`, which three did only
  around the time the MR opened. One left out `Stage:`, so its card said "unknown" to the end.
- [x] Two tickets that change the same code ran at once, and both built the same row selection.
  Before a claim, warn when a ticket names another open one as its base, or let it wait.
- [x] Reviewers copied the kit to a temporary folder, where the guard blocks its files, so one
  could neither test its second review nor delete the copy. Have the review skill use the
  ticket's own clone.

## Found in the second live round

Seven tickets on 2026-12-24, with recurring tasks and `Waits for:` in real use for the first time.

- [x] A claim made while Up Next refreshes could be refused with an empty popup.
- [x] `factory.format` asked for old long lines to be wrapped by hand, and counted them as a failure.
- [x] Clean-up cards came before a ticket that needs an answer.
- [x] Reviewers said `ruff` and `mypy` weren't installed. The profile now says where they are (#127).
- [x] A ticket that was just claimed showed only its key until its first look at the tracker, a minute or so.
  Up Next already knows its title.

- [ ] A question is posted to the ticket seconds after the person already answered it on the board, when the
  answer arrives during a pass. It happened twice.
- [ ] An agent wrote its state comment into `STATE.md`, so the factory couldn't see `Next: review`, and the ticket
  sat under Not Running for 14 minutes. Check the file's fields when a run ends, and have the agent fix them.

## Use everything without a mouse

The dashboard is done. A small letter moves or opens something; Shift and a
letter changes something. Press ? on the board for the list.

- [x] Clicking the ticket that is already selected keeps it selected. Escape, or
  selecting another ticket, unselects it.
- [x] The arrow keys move between tickets: up and down in a column, left and
  right between columns.
- [x] Hot keys for a ticket's buttons, shown on the buttons. They have to work while
  the cursor is in the text box, so they need a modifier key.
- [x] Everything else on the dashboard: the filter, Halt All Tickets, the sidebar, the
  full-context panel, and the popups, which only close with their X today.
- [x] A list of the hot keys, opened with a key.
- [x] Claiming in Up Next.
- [x] Sorting and filtering on Completed Tickets.
- [x] The other pages: sorting and filtering on Model Usage.
- [x] The other pages: Check Again on Factory Issues.
- [x] The Recurring page: arrow keys select a suggestion or a task, and each
  button on it has a hot key.

## The factory improving itself

Today each ticket's `retro` proposes kit changes, and recurring tasks suggest work. A person still merges
every change to the kit. Most useful first.

- [ ] Prove that a kit change helps: when an MR changes a skill, `AGENTS.md` or a model, run `factory.replay` on
  `evals/cases/` before and after, and put both scores in the MR. Today that is a step someone has to remember.
- [ ] More cases to test it on. There are six: two fixed bugs and four traps. Turn each mistake a real run made
  into a case, starting with the ones listed in this file.
- [ ] Notice its own trouble: a ticket that sits still, a run that failed or was repeated, a review that asked for
  the same thing again. Make them suggestions on the Recurring page, with no model call to find them.
- [ ] Run the batch `retro` on a schedule, as a recurring task. It has never been run, so what repeats across
  tickets is only found by hand.
- [ ] See if an accepted change worked: compare failed runs, second reviews, corrections by a person and time to a
  ready MR for the tickets before and after it. Propose taking it back when nothing got better.
- [ ] Try the finished change as a person would, before it is called ready: use the page, look at screenshots,
  try the odd cases. The visual faults of 2026-12-24 passed both the agent and its review.
- [ ] Learn from what a person changes in a plan or asks for after a review: collect those across tickets, and
  propose a rule or a check once the same one comes up again.
- [ ] Go back by itself to the version before when the factory doesn't come up healthy after an update.
- [ ] Remove as well as add: find rules, skill steps and profile notes that no recent run needed, or that say the
  same thing twice, and propose shorter ones.
- [ ] Limit what it may propose about itself: the guard, the gates, the merge rules and its own test cases change
  only when a person asks, checked by a gate and not only by the text in `AGENTS.md`.

## Ideas to look into

- [ ] First, before building any of these: check each against what the factory is for,
  turning ready tickets into MRs that a person reviews. Decide whether it belongs
  here, in a tool of its own, or nowhere, so that one tool doesn't do too much. The two
  sidebar tabs below reach furthest: one follows other people's work, the
  other starts work without a ticket.
- [x] A tab in the board's sidebar for recurring tasks: work that gains from an AI
  looking at it regularly without much input from people, such as codebase
  maintenance and research on new ideas for the codebase.
- [x] Show CI progress when a card is clicked: every CI run in progress, which
  repo it is for, the name of the step it is on, and that step's number out of
  the total ("portal: Run tests, step 4 of 9"). GitHub lists each job's steps.
  GitLab lists jobs and stages, not steps, so there it would be job x of y.

## Low priority

- [ ] The `keys` browser check failed once on "the last ticket is scrolled into view". The
  simulator may have moved or grown a card between the last key and the look.
- [ ] Read the trackers' own "is blocked by" links too. Today a ticket waits only for those that
  a `Waits for:` line in its text names.
- [ ] Codex conversations on the board. `factory/latest.py` only reads the logs
  Claude Code keeps, so a Codex agent's messages and context are blank.
- [ ] Have the Agents light check that the agent's program is signed in, not
  only that it is installed.
- [ ] Bitbucket Cloud. Its API differs from Data Center, which is what
  `factory/bitbucket.py` talks to.

## Not planned

- A tab in the board's sidebar for what other people are up to, from their Jira tickets, GitLab or GitHub
  MRs, and so on. It wouldn't help turn a ticket into a reviewed MR, and those tools already show it (ticket 99).
  Nor a warning when someone else's open MR touches the same files: a real conflict is found anyway.
- Jira Cloud. It identifies people and searches differently from Jira Data
  Center, so it would need its own adapter.
- Linear and Azure DevOps.
- Following a change after it is merged: watching its deployment, or reopening its
  ticket. A new problem gets a new ticket.
- Alerts, and usage per ticket.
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
