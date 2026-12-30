# Workflow

## Ticket states

Humans own ticket statuses. The agent moves a ticket in one way only:
`ready` -> `in_progress`, when implementation starts. Everything else is a
label, and the set is small:

| Label | Meaning | Next step |
|---|---|---|
| `ai-ready` | A human hands the ticket to the agent | It is up next on the board. A person picks it there, or the supervisor claims it itself (`claim = "auto"`) |
| `ai-claimed` | One agent owns the ticket (the lock) | The agent works it |
| `ai-complete` | Every MR is merged and the agent has finished | A human closes the ticket. That person's other factories list it as finished |
| `ai-task::passed` (on an MR) | The agent's checks passed and the evidence is attached | A human reviews and merges |
| `ai-task::failed` (on an MR) | The checks failed or the agent stopped: an acceptance criterion can't be met, or it is blocked (a protected path, a missing repo, a gate it cannot fix) | A human triages or reassigns |
| `ai-task::needs-attention` (on an MR) | The agent needs a human: questions are waiting, most checks passed and the gaps are listed on the ticket, or a fix after the review wasn't reviewed again | A human answers, approves, or decides whether the gaps matter |

`ai-task::passed` means only that the agent's checks passed, never that a
human approved. A ticket itself only ever carries `ai-ready`, `ai-claimed` and `ai-complete`. A test factory has its own set, such as
`ai-test-ready` (README, "Trying a change to the kit").
The status goes on each of its open MRs, one at a time: setting one removes the
other. Bitbucket's pull requests have no labels, and a ticket without an MR has
nowhere to show one, so there a comment on the ticket and the board say that the agent
needs a human. The ticket's state comment (see `factory-step`) says which case a
label stands for, such as "waiting on spec approval" or "questions
unanswered for 5 days".

A ticket with `ai-claimed` is not picked up as new work. To retry, a human
removes the label and claims it again. The agent keeps `ai-claimed` whatever
happens. Only a human releases a ticket,
by removing `ai-claimed` or telling the agent to.

### Human gate

Every change needs a human approval before it merges, whatever its label.
The code tool enforces this, not agent behaviour: protected branches, merge
approval rules that require a human, and approval by the MR author or
committer turned off, so no agent account can approve or merge.

### Several people, the same tickets and repos

Each person runs their own clone, with their own keys. The ticket and code tools
are what they share, so coordination happens there:

- **Claim before work.** A ticket belongs to one person's agent at a time:
  the one assigned to it, with `ai-claimed` on it. `pull` checks the ticket (the
  label and the assignee) and the repos (an `ai/<KEY>` branch or an open MR,
  through `git ls-remote` and the MR list). It claims the ticket only if
  nobody else has, and only with the go-ahead. If someone else holds it,
  stop and say who. Your factories on two computers count as two: when both
  claim a ticket at once, the first one gets it.
- **Stale claims.** A claim with no ticket activity, branch push or state
  update for the agreed time (default: 3 working days) counts as stale. A
  human releases it by removing the label or reassigning the ticket. An
  agent never takes over someone else's claim on its own.
- **State on the ticket.** Each ticket has one agent comment holding its
  state summary, updated in place at every stop (see `factory-step`). Anyone
  can see where a claimed ticket stands. A new owner, or a fresh clone, can
  rebuild `tickets/<KEY>/` from that comment, the branch and the MR.
- **Your tickets only.** Each agent replies on and pushes to only the
  tickets its own person's agent claimed, and their MRs (see `respond`).
  In the supervisor's `any` mode that can be a ticket assigned to someone
  else, who stays the assignee.
- **Kit branches carry your name.** On this repo, use
  `ai/<kind>-<id>-<user>`, where `<user>` is your username on the code tool, so two
  people's kit MRs never share a branch.

```mermaid
stateDiagram-v2
  [*] --> ready: human adds ai-ready
  ready --> claimed: agent adds ai-claimed
  claimed --> needs_attention: readiness fails, questions, spec to approve
  needs_attention --> claimed: human answers or approves, removes the label
  claimed --> passed: gates and review pass, MR opened
  claimed --> needs_attention: MR opened with listed gaps
  claimed --> failed: a criterion can't be met, or blocked
  passed --> [*]: human merges, deploy, monitor, maintain
  passed --> claimed: change requested on the MR
  failed --> [*]: human triages or reassigns
```

## Stages

One session runs stages 1 to 7 without stopping (`factory-run`), and ends when
the MR is open. A second agent reviews the MR. After that, only news wakes the
first one again. `factory-step` runs a single stage. The state is in
`tickets/<KEY>/STATE.md`, so a lost session can be rebuilt.

```mermaid
flowchart LR
  T[ticket] --> W[work agent: plan, build, test, open MR]
  W --> R[review agent: findings on the MR]
  R -- findings --> N[inbox]
  P[comments, ticket edits] --> N
  CI[failed CI, conflicts] --> N
  N -- "quiet, and CI done" --> F[work agent: fix, push once, reply]
  F --> H[human reviews and merges]
  R -- nothing found --> H
```

The supervisor waits so that the agents don't have to. It holds news until
nothing more has arrived for `quiet_minutes` and CI has finished, up to
`max_hold_minutes`, so one run handles all of it. A conflict wakes the agent
right away, because resolving it starts CI again, and so does anything you or
your `people` write. When any MR merges to a repo, every ticket in that repo is
checked for conflicts in the next pass. It learns how long each repo's CI takes
and looks again when a run should be done. A passed run wakes nobody.

1. **Readiness** (`readiness`): repo identified, acceptance criteria stated,
   verification known, scope bounded. Failures go back to the reporter.
2. **Triage** (`triage`): easy or hard, and which repos.
3. **Plan** (`spec`): approach, changes by repo, tests, risks.
4. **Design** (`design`): the interface changes as short sample code, no
   bodies. A human approves plan and design before any code is written when
   the ticket is hard or a public interface changes.
5. **Build** (`implement`, `tdd`): in the cloned repos, using each repo's own
   tooling, following the plan and design.
6. **Test** (`gates` and the repo's commands): full tests, lint, the ticket's
   verify steps and the mechanical gates. A failure goes back to build, up to
   the attempt limit.
7. **Publish** (`pr`): one `ai/<ticket>` branch and one MR per changed repo
   (a stack only when the person asks: `stacked-mrs`). No go-ahead needed.
   A repo listed in `[code] branch_only` gets the branch, and an MR
   only when a person asks.
8. **Review** (`review`): a second agent, on another model, reads the MR against
   the ticket, the design and the repo's standards, and comments on it. It only
   suggests: it works in the ticket's own clone, changes nothing, and runs no
   tests, lint, type checks, builds or browser checks.
9. **Collaborate** (`respond`): handle review findings, comments, failed CI,
   conflicts and ticket edits, on the agent's own branch only. The agent
   resolves conflicts itself, and the MR says how, with a warning at the top if
   the resolution had major consequences.
10. **Deploy** (`deploy`): after a human merges, ship the repo's way, each
    step with the person's go-ahead.
11. **Monitor** (`monitor`): watch the profile's signals and the acceptance
    criteria where the change runs; recommend rollback if it is unhealthy.
12. **Maintain** (`maintain`): follow-up tickets and profile fixes.
13. **Retro** (`retro ticket`): whenever a ticket run stops, at any stage,
    note what the kit got wrong or lacked. A concrete fix is
    noted as a lesson; only something serious gets an MR at once.

## Gates

`python3 -B -m factory.gates` checks every diff before anything is pushed; the
`gates` skill lists what it checks and how to run it. There is no size gate. A
repo's profile may add protected paths and choose MR sections; it never
removes a gate.

## Where plans and decisions live

| What | Where |
|---|---|
| Working plan and design | `tickets/<KEY>/SPEC.md`, `DESIGN.md` |
| Plan for approval | A comment on the ticket; the approval is recorded there |
| What was built | The MR description, which links the ticket |
| Lasting technical decisions | ADRs in the repo where it keeps them, in the same MR as the code; otherwise `docs/adr/` beside its profile |
| Vocabulary | The repo's `GLOSSARY.md`, or the one beside its profile |
| Decisions across repos, customer decisions | `repo_profiles/shared/` or a group profile (`repo-profile`, "Where records live") |
| Product requirements, cross-team docs | Confluence, read as input; the agent doesn't write ticket plans there |

A repo's profile may name other places. See the `spec` skill.

## Repo profiles

A repo's profile (`.software-factory/PROFILE.md` in the repo, else
`repo_profiles/<name>/PROFILE.md` in the kit) holds what the factory knows about it that the
repo does not say itself: build, test, lint and run commands, MR format,
merge order, extra protected paths, conventions, gotchas and per-skill notes.
The repo's own files win when they disagree; the process rules and gates win
over both. See the `repo-profile` skill.

## Multi-repo tickets

One ticket may change several repos. Write one ticket; don't split it.

- The agent works out the repos from the ticket's text and the code (`triage`).
  A `Repo:` line in the text says where to start, and isn't a limit.
- Each repo is cloned into `repos/<name>/`; the agent works from the parent.
- Gates and each repo's commands run per changed repo.
- Every changed repo gets the same branch name and its own MR, which names the
  others and the merge order (shared config usually first). Untouched repos
  get nothing.
- If a repo turns out to be needed partway through, ask for it, clone it, and
  keep the work so far.

## Working with people

- **Ticket comments:** short updates at milestones, numbered questions when
  information is missing, and a note in the state comment after a quiet
  period.
- **MR comments:** classify each as question, change request, ambiguous or
  acknowledgement. Answer questions, push fixes to the agent's own branch for
  change requests (bounded rounds), ask when ambiguous. `/apply` on someone
  else's MR opens a follow-up MR instead of pushing to their branch. Humans
  resolve threads.
- **Who to listen to:** only people the team names. The agent's own
  comments, which start with `[factory]`, are never read as replies.

## The terminal in the board's page

A panel with an agent's conversation has an **Open Terminal** button (hot key O): a ticket's full context, Check
of Operations, and Set Up With Agent. It opens that conversation in your agent program, inside the panel, as
`python3 -m factory attach <KEY>` does in a terminal of your computer. Ctrl+] leaves the terminal; the other keys go
to the program. Show Conversation and Show Terminal switch views and the program keeps running.

### What it runs

Only the agent program's resume command for that session. The page names a ticket or a conversation, never a
command. No shell is behind it: when the program ends, the terminal ends.

- A ticket: `[agent] attach`, as `attach` builds it.
- Check of Operations and Set Up With Agent: the run's own command without its prompt, so the same tool rules hold.
  Only a command with `-p {prompt}`, as Claude Code's has, can be turned into this; other programs get no button.

### Who drives

One terminal or run at a time. If the agent is at work, the page says so and asks before it stops it. A ticket
becomes yours, and closing the panel or the terminal offers to hand it back. The other two conversations are not
run by the factory while their terminal is open.

It closes on Halt All (or a halt of that ticket), when the factory gets the ticket back, when the setting is turned
off, when the board stops, and 10 seconds after no page shows it.

### What it can't do

- **It can't stop Claude Code's shell mode.** A line that starts with `!` runs a command in your shell, past every
  permission rule, and Claude Code has no setting that turns this off. So whoever has the board's link can run any
  command as you, from any terminal here, Check of Operations and Set Up With Agent included. That risk is accepted.
  In those two the board drops `!` and Shift+Tab (which changes the permission mode) from what you type, which stops
  accidents and nothing more. Turn the terminal off if the link may reach someone you wouldn't give a shell.
- Anyone with the board's link can type into it. It has the same token, Host and Origin checks as every action.
- No images or files can be dropped into it, and it has no audio bell.

### Turning it off

**Terminal in the Page** on Settings, or `terminal = false` under `[supervisor]` in `factory.toml`.

The terminal is drawn by [xterm.js](https://github.com/xtermjs/xterm.js) 6.0.0 and its fit add-on 0.11.0, both kept
in `factory/web/`, so it needs no internet. The simulator runs a stand-in program in it.

## Intake

Tickets can be drafted from email, `/followup` comments on MRs or issues, or
monitoring findings (`factory.alerts` writes these from the `[[monitor]]`
checks in `factory.toml`). Every draft goes through the same readiness checklist.
Duplicates (same message, thread, or request) go to the first ticket with a
"related report" comment. Drafts are not marked ready; a human does that.

## Feedback

Every ticket run ends with `retro ticket <KEY>`, which writes
`tickets/<KEY>/RETRO.md` and notes a lesson only when the run showed a
specific fix (`factory.lessons`). Once a day one run collects the new lessons
into one MR on this repo. Something serious gets its own MR at once. After a batch of tickets, the `retro` skill scores them
(verbosity, wasted tool calls, excess tests) and proposes changes to the
skills as an MR on this repo. It never applies them itself.
