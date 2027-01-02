# software-factory

A kit of markdown skills that turns ready tickets into verified,
human-reviewed merge requests. Claude does the work in a local workspace,
checks it against mechanical gates, and hands it to people. **The AI never
merges.**

Every step is a skill that Claude Code loads natively. The code in `factory/`
is standard-library Python: the supervisor that runs agents unattended, and
the checks that shouldn't depend on an agent's judgement.
Other agents (Codex, Cline, and so on) get the rules from `AGENTS.md` and can
follow the skills as plain instructions.

## New here?

Nobody has to show you around. Start your agent (`claude`) in this folder and type `/onboard`: it walks you from
nothing to your first merged ticket, one step at a time. Or do the same by hand:

1. `python3 -m factory try` opens a practice board with made-up tickets and a tour of every page. It needs no settings
   and touches nothing real.
2. `python3 -m factory` opens the board. With no `factory.toml` it writes a small one and opens Settings, which lists
   what is missing. No agent starts and no ticket is claimed until that is filled in and works.
3. A new board points to Getting Started, which stays in the sidebar's last drop-down, Settings & Help. It lists what
   the board can do, with a button to each, has the tour and a practice board, and shows what each of your repos still
   needs: **Make Setup Ticket** has an agent add it.

### What a repo needs

| What | Why | Who adds it |
|---|---|---|
| `.software-factory/PROFILE.md` | How to build, test, check and ship the repo | The setup ticket |
| `AGENTS.md` or `CLAUDE.md` | Points any agent to the profile | The setup ticket |
| Tests | Without them no agent can show that a change works | A ticket of its own |
| CI | Runs the tests on every MR, and wakes the agent when they fail | A ticket of its own |

`python3 -B -m factory.onboard` prints this for your repos, and `/onboard <repo>` sets one up in your session. A
branch-only repo gets none of these files: its profile stays in this kit.

Once a repo is set up, **Learn This Repo** beside it on Getting Started makes a ticket that has an agent study it, or
several together: what must run, what hardware it needs, how to measure and show a change, and what an approver must see.
**Make Setup Ticket** can ask for that at once. The factory knows a repo was learned by the `LEARNED.md` beside its
profile, and the button then says **Refresh What Was Learned**: that looks only at what changed since. `/learn-project <repo> <repo>` does the same in your session.

## Quick start

First, in this folder, `python3 -m factory` opens the board; fill in Settings there. (`python3 -m factory setup` asks
for the same in the terminal.) A token goes in `~/.config/software-factory/env`, never in `factory.toml`, and git has to
fetch and push without asking for a password. Then start your agent at the root of this repo, so the kit applies to
every repo you clone under `repos/`.

This file is enough. Every other setting has a standard value:

```toml
[code]
kind = "github"

[code.projects]
portal = "my-org/portal"

[scope]
user = "<your username>"
```

```
/workspace add git@gitlab.example.com:web/portal.git   # clone it and draft its profile
/factory-run PROJ-123                                  # one ticket, start to MR
```

`factory-run` goes from ticket to open MR in one session. It stops early only
for an unclear ticket, a hard plan to approve, or a blocker. A second agent
then reviews the MR, and comments, failed CI and conflicts restart the first
one. To run or redo a single stage, use `factory-step`:

```
/factory-step plan PROJ-123      # SPEC.md: approach, tests, risks
/factory-step design PROJ-123    # DESIGN.md: interface changes as sample code
/factory-step approve PROJ-123   # you approve the plan and design
/factory-step build PROJ-123
/factory-step test PROJ-123
/factory-step publish PROJ-123   # opens the MR; a human merges
/factory-step review PROJ-123    # in a new session on a different model; see docs/models.md
/factory-step respond PROJ-123   # review findings, comments, failed CI, conflicts
/factory-step deploy PROJ-123    # the repo's way of shipping, with your go-ahead
/factory-step monitor PROJ-123
/factory-step maintain PROJ-123  # follow-ups, profile fixes
/factory-step retro PROJ-123     # what would make the kit better or faster
/factory-step next PROJ-123      # runs whatever STATE.md says is next
/factory-step status PROJ-123
```

### Run the factory

It claims tickets, runs their agents and shows them all on a board. In this folder:

```
python3 -m factory try       # a practice board
python3 -m factory setup     # ask in the terminal instead of on the board
python3 -m factory           # start it and open the board
python3 -m factory stop
python3 -m factory status
python3 -m factory update    # stop, get the newest version, start again; go back if it doesn't come up
python3 -m factory boot on   # start by itself with this computer
python3 -m factory attach <KEY>  # open a ticket's agent in this terminal
```

Your factories tell each other what they finished. A merged ticket gets the label `ai-complete` and a comment with its
MRs, and within about ten minutes it is under Completed Tickets in each factory with your account. For tickets that were
finished before the factory did this, run `python3 -B -m factory.history share` where they are listed. It says what it would mark,
and does it with `--yes`.

Activity, Timeline and the other reports count only what ran on this computer. To bring those along too, save them
there and add them here, with the factory stopped:

```
python3 -B -m factory.history save ~/Downloads/factory-history.zip
python3 -B -m factory.history add ~/Downloads/factory-history.zip
```

### Many repos at once

Repos can come from one GitLab group, GitHub organization, Bitbucket project or Bitbucket Cloud workspace, or from
one repo's submodules.
Press Import Repos on the board's Settings page, or run this. It lists what is there and asks which to leave out
and which are branch only, such as a subcontractor's. Branch Only in Settings also takes a whole group or project by its
path, such as `team/contractors/`, for every repo in it:

```bash
python3 -m factory import web/apps
```

A repo is cloned when a ticket first needs it.

### Team settings

People who use the factory for the same repos can share one file of settings. It has the same names as
`factory.toml`: the code and ticket tools and their addresses, the repos and their branches, ticket projects, the
models and their ranking, the MR template, and the approved reviewers. Anything else in it is ignored, and Settings names what was.
Export Team Settings on the Settings page writes one. Each person names it in their own `factory.toml`:

```toml
[team]
file = "../team-settings/factory-team.toml"
```

or, for a file in a git repo that they can read, which the factory only fetches from:

```toml
[team]
repo = "git@gitlab.example.com:acme/factory-settings.git"
file = "factory-team.toml"
branch = "main"
```

What the team file sets is locked for you: Settings shows it and says so, and your own value for it in
`factory.toml` isn't used. What it leaves out is yours to set. A new version is taken up by itself (a repo is asked
every five minutes). A file that can't be read or is broken leaves the last good copy in use. Whoever can change the
team file can change which address your tokens are sent to, so give only people you trust with that the right to
push to it.

### Approved reviewers

By default anyone who can push to a repo can ask the agent for changes in an MR comment. To narrow that, list the
usernames, in the team file or in your own `factory.toml`:

```toml
[scope]
reviewers = ["ann-lee", "bob"]
```

The agent then changes code only for those accounts and for you. It still reads and can answer other comments.

### Environments

Under Monitoring, the board's Environment Health page shows how your test and live environments are, their numbers
side by side, and what changed in the last day. Suggested Fixes lists each problem worth a ticket, worked out from
the kept looks without a model: Make Ticket fills in New Ticket, and Not Now hides one until it gets worse or comes back. Investigate With an Agent looks for the cause of one problem in your code. To have that done regularly, add the recurring task Check Operations: an agent reads what the checks found together with your code. It reads runtime logs only when their lines are in a file for its run, which the factory doesn't write yet. Until you add one it shows made-up data, and says so.

Environment Settings, also under Monitoring, adds and changes environments and their checks. It has a sample to copy
into `factory.toml` and every kind of check: CloudWatch alarms and metrics, CloudFormation stacks, EC2, S3, ECS, RDS,
a web address, and a command of your own.

- An environment has `name`, `checks`, and `defaults` that each of its checks gets, such as `region` and `profile`.
- `match` picks things by name or pattern (`portal-*`). `warn_above`, `bad_above`, `warn_below` and `bad_below`
  judge a number. `repo` fills in the repo of a ticket made from a problem.
- AWS is read through your own `aws` program and its sign-in, so give `profile` one that may only read
  (AWS's `ReadOnlyAccess`, or less). The factory passes on no AWS setting from your shell.
- Keys that change every few hours can be pasted on Environment Settings, per environment, as `export NAME=value`
  lines or an AWS credentials section. They are used for that environment only, are never shown again, and stay in
  the board's memory until it restarts. A command check gets only the names it lists, as `keys = ["PORTAL_TOKEN"]`.
  It reads them on its standard input and needs `keys_from = "stdin"`; without that it gets none.
  Environment Health says when they ran out. [What protects them, and what doesn't](docs/pasted-keys.md).
- Set Up Monitoring With Agent, at the top of Environment Health (Refresh Setup once it has saved), has an agent read
  your repos and propose the environments, checks and adapters in `plugins/` that fit them. It can only read. You see
  every file's code, and nothing is written until you press Install and Save. A plug-in may rewrite a whole
  Monitoring page. Turning it off in Pick Features brings the kit's back.
- Check Operations With an Agent, on Environment Health, starts a conversation with an agent that goes through what
  the checks found and then the CloudWatch logs. It only reads, never gets the keys, and counts as one of the agents
  at work. Press V to read and answer it.
- For anything else, `kind = "command"` runs a program that prints a JSON list of `{"name", "status", "detail",
  "metrics"}`, or whose exit code counts. A new kind is one function in a `factory/probe_*.py` file.

### Learning

Under Learning, the board's How Does This Work? page takes a question about your code, which may span several repos.
An agent reads what is pushed to them and writes a page with architecture and flow diagrams, following the `teach`
skill. It only reads, and counts as one of the agents at work, so it waits while tickets need them all.

A follow-up question may rewrite the page until you press Save Page. After that answers stay below it, and Add to Page
puts one in. All Lessons lists each with its topic and repos, to filter on. File names in a lesson link to the code it was read from. The factory checks
once a day whether those files have changed since, says so on the lesson, and
**Refresh** writes it again; on a saved page it asks you to confirm first.
Until you have one, the page shows an example lesson that says it is one. A lesson is kept under `state/notes/`
until you delete it: its page as Markdown headed by `title`, `repos` and `topic`, and beside it what you asked.

### Plans

The board's Plan Work page is an open space to draw tickets in, with an arrow from each to the ones that wait for it.

1. Add tickets with a title, a repo, a description and acceptance criteria, and connect them.
2. Plan All Tickets starts an agent that only reads. It suggests better text, criteria, arrows and missing tickets, and
   asks what only you can know. Plan This Ticket asks about one ticket, or those you mark with Shift and a click: the
   others are context, and stay as they are. You can say what you want first. Nothing changes until you take a
   suggestion.
3. Make Tickets makes them in Jira, GitLab or GitHub, those that others wait for first. Each says `Waits for: PROJ-12`,
   which is what the factory goes by, and gets the tool's own "is blocked by" link where it has one.

Execute Plan shows the same drawing with how far each ticket is. After Start Plan the factory claims each of its
tickets by itself, as soon as the ones it waits for are merged and there is room. For those tickets a merge is
enough: the one before need not be closed. If it is closed without a merge, the ones after it wait until you line them up.
Tickets of a plan that isn't started are left out when the factory claims by itself. You still
do every merge.

## The factory

### The flow

```mermaid
flowchart LR
  T[Ready ticket] --> R{readiness}
  R -- fails --> Q[ask the reporter]
  R -- passes --> TR{triage}
  TR --> PL[plan]
  PL --> D[design: sample interface code]
  D -- hard or interface change --> AP[human approves]
  D -- easy --> I[build]
  AP --> I
  I --> G{test + gates}
  G -- fail --> I
  G -- pass --> P[branch + MR]
  P --> RV[review by a second agent]
  RV --> C[findings, comments, CI, conflicts]
  C --> HM[human merges]
  HM --> DP[deploy, with go-ahead]
  DP --> M[monitor]
  M --> MT[maintain]
  MT --> RT[retro]
```

The core stages are plan, design, build, test, deploy, monitor and maintain.
The rest are checkpoints around them. Every run ends with `retro`, whatever
the outcome. Each stage reads and writes `tickets/<KEY>/`, so it can start in a
fresh session. Labels, states and gates: [docs/workflow.md](docs/workflow.md).

### Factory skills

| Skill | What it does |
|---|---|
| `factory-run` | One ticket from start to open MR in one session, then whatever comes back on it |
| `factory-step` | One stage at a time, with the ticket's state in `tickets/<KEY>/STATE.md` |
| `workspace` | Clone and sync repos into `repos/`, and pull a ticket into `tickets/` |
| `readiness` | The four checks a ticket must pass before work starts |
| `triage` | Easy, medium or hard, and which repos |
| `spec` | The plan: approach, changes by repo, tests, risks; where it gets posted |
| `design` | The interface changes as sample code, for approval before building |
| `implement` | The code change, test-first; how to keep builds and tests fast |
| `gates` | Mechanical checks before any push: protected paths, skipped tests, comments, the repo's commands |
| `review` | A second agent's review, which the factory posts on the MR: spec and standards separately, plus three lenses for big changes |
| `pr` | The MR description template |
| `flow-diagram` | The template's Flow Diagram: how work moves through the change, as one small Mermaid diagram |
| `respond` | Ticket answers, MR comments, failed pipelines, and rebases when the target branch moves |
| `multi-repo` | One ticket across several repos: one branch name, one MR per repo, merge order |
| `stacked-mrs` | One ticket delivered as a stack of small MRs, when you ask for one |
| `deploy` | Ship the repo's way, each step with a go-ahead |
| `monitor` | Check the deployed change against the profile's signals and the acceptance criteria |
| `maintain` | Follow-up tickets and profile fixes after a healthy deploy |
| `retro` | After every run: what the kit got wrong and what would have been faster. A fix is noted as a lesson, and one run a day collects the lessons into one MR. Also grades batches of runs. |
| `track` | Have the supervisor follow a conversation you started, hand its ticket to the factory, or take it back |
| `intake` | Draft tickets from email, `/followup` comments or monitoring, and split oversized work |
| `onboard` | Walk a new person from nothing to a first merged ticket, or set up a repo for the factory |
| `repo-profile` | Keep each repo's commands, MR format, conventions and speed notes |
| `import-rules` | Keep each repo's parts apart with allow and deny rules on Python imports and C++ includes |

### Repo profiles

Each repo can do things its own way: a different MR format, a build that needs
a special flag, a test that is always flaky. Each repo keeps that in its own
`.software-factory/PROFILE.md` (start from `repo_profiles/TEMPLATE.md`), so it
changes with the code. A branch-only repo's stays in the kit, in
`repo_profiles/<name>/PROFILE.md`, as does one not moved into its repo yet.
`/workspace add` drafts a profile
from the repo's CI, build files and templates, and you confirm it. Skills read
the parts they need, and `retro` proposes fixes when a run hits something
repo-specific. See the `repo-profile` skill.

### Where things live

| What | Where |
|---|---|
| Cloned repos | `repos/<name>/` |
| A ticket's working files (plan, design, test and review results, state) | `tickets/<KEY>/` |
| A ticket's own clone of a repo | `worktrees/<KEY>/<name>/` |
| Warm build trees and shared builds | `builds/<name>/` |
| Rate-limit ledger (local to the machine) | `state/rate-limits.tsv` |
| Plans for approval | A comment on the ticket |
| Lasting decisions | ADRs in the repo where it keeps them, otherwise beside its profile |
| Decisions across repos, customer decisions | `repo_profiles/shared/` and group profiles |

`repos/`, `tickets/`, `worktrees/`, `builds/` and `state/` are gitignored. More detail:
"Where plans and decisions live" in [docs/workflow.md](docs/workflow.md).

### Several people

Each person runs their own clone with their own keys, against the same
tickets and repos. The agent claims a ticket (assignee plus `ai-claimed`, and
no one else's `ai/<KEY>` branch) before working it. It keeps the ticket's
state in one agent comment there, and only acts on its own person's tickets
and MRs. Details: "Several people, the same tickets and repos" in
[docs/workflow.md](docs/workflow.md).

### Speed and cost

We pay per request, and builds are slow, so the kit tries to keep both down.
It sends independent calls together and never sits idle on a build. It
builds in a warm build tree while editing in another checkout, and runs the
narrowest test first. See the "Cost" section of `AGENTS.md`, `implement`
("Speed") and `worktree`. Each `retro` looks for the next speedup.

### Bringing it to an existing factory

To merge this kit into a factory that already works, follow
[docs/porting.md](docs/porting.md). The existing factory stays the base, and
this kit contributes ideas in small MRs that can be piloted and reverted.

### Using Codex

Codex runs the same kit. It reads `AGENTS.md` natively, and finds the skills
through `.agents/skills`, a symlink to `.claude/skills`, so both agents
share one copy.

- **Start a skill** with `$name`: `$factory-step plan PROJ-123`, where Claude
  Code uses `/factory-step plan PROJ-123`.
- **Manual-only skills** (marked *manual* below) carry
  `agents/openai.yaml` with `allow_implicit_invocation: false`, so Codex
  runs them only when asked by name.
- **Hand over** with `jam codex ...`. Tiers in `docs/models.md` can mix
  `claude:` and `codex:` models, and review prefers the other agent.
- **If the symlink is missing** (for example after a file transfer): run
  `mkdir -p .agents && ln -s ../.claude/skills .agents/skills`. Where
  symlinks don't work, copy the folder instead (`cp -R .claude/skills
  .agents/skills`), and copy it again after skills change.
- **Check on the remote machine:** that Codex lists the skills (`/skills`, or
  ask it), that `$skill` works, how `jam codex` picks a model, and Codex's
  rate limits. These come from Codex's docs, not from a test run.

### Running it safely

The rules in `AGENTS.md` are instructions; the environment should enforce
them. [docs/isolated-environment.md](docs/isolated-environment.md) covers
protected branches and a Developer-role bot account on GitLab, a dedicated
user and a CI-image container on the machine, and a checklist for the remote
machine.

## Plug-ins

A plug-in is a Python file in `plugins/` that adds something your project needs, or takes the place of something the
kit has. The kit never puts a file of its own there, so updating the kit doesn't conflict with your plug-ins. Change
`factory/` only for what every copy of the kit should have.

The start of a file's name says what it is:

| File | Holds | For |
|---|---|---|
| `tickets_<name>.py` | `TICKETS = {"<kind>": <class>}` | A ticket tool, with the methods of `Issues` |
| `code_<name>.py` | `CODE = {"<kind>": <class>}` | A code tool, with the methods of `CodeHost` |
| `model_<name>.py` | `MODELS = {"<program>": Access(...)}` | How models are reached |
| `probe_<name>.py` | `PROBES = {"<kind>": <function>}` | A kind of environment check |
| `tab_<name>.py` | `TAB = Tab(...)` | A page of the board |
| `extra_<name>.py` | `EXTRA = Extra(...)` | An addition to a page |

A name the kit has too, such as `jira`, `claude` or a page's name, takes the place of the kit's. Deleting the file
brings the kit's back. Ticket, code and model plug-ins are read when the factory starts; restart it after changing one.

A plug-in that can't be loaded is left out and named under Factory Issues. Two plug-ins that bring the same name are
named there too, with the one that is used. A page or addition whose view fails says why where the view would show.

A plug-in imports what it needs of the factory from `factory.api`, and nothing else in `factory/`. The tests check
it. A name in `factory/api.py` stays, so the rest of the factory can change without breaking a plug-in. To change a
page of the kit a little, take it with `kit_tab("<name>")`.

### Add one

1. Write the file in `plugins/`, and a test in `tests/test_plugin_<name>.py`.
2. Open an MR in your copy of the kit. A plug-in runs with your tokens, so read it as you would the kit's own code.
3. After updating the kit, run your plug-ins' tests. An update merges cleanly but can still change how a name behaves.

### Reach models another way

Claude Code and Codex are built in. For another harness or gateway, write `plugins/model_<name>.py`:

```python
from factory.api import Access


def models(start, env):  # the models on offer
    return [{"model": "local-large", "name": "Local Large", "source": "Gateway", "efforts": ["low", "high"]}]


def limits(settings):  # what is left of each one's limits; `settings` is [limits]
    left = {"unit": "requests", "per": "hour", "limit": 300, "left": 200}
    return [{"model": "local-large", "name": "local-large", "chosen": False, "shares": [], "limits": [left]}]


def read(returncode, stdout, stderr):  # what a run printed, as the factory reads it
    return {"result": stdout.strip(), "is_error": returncode != 0}


MODELS = {
    "gateway": Access(
        commands={
            "first": ["gateway", "run", "--session", "{session}", "{prompt}"],
            "resume": ["gateway", "run", "--resume", "{session}", "{prompt}"],
            "model_args": ["--model", "{model}"],
        },
        effort_args=("--effort", "{effort}"),
        sign_in="run gateway login in a terminal",
        source="Gateway",
        models=models,
        limits=limits,
        read=read,
    )
}
```

Then, in `factory.toml`:

```toml
[agent]
harness = "gateway"     # the program the plug-in's commands run
```

- `commands` covers `first`, `resume`, `attach`, `suggest`, `ops`, `ops_resume` and `model_args`. Each command takes the
  placeholders Claude Code's does (`factory/config.py`). One that you leave out runs nothing, so work never goes to
  another provider by mistake. What `factory.toml` gives itself stays.
- `suggest` and `ops` runs answer you and must not be able to change anything.
- In `read`, put "rate limit" or "Not logged in" in the result when a run ends for that.
- **The kit's guard and permission rules are set up for Claude Code** (`.claude/settings.json`, `hooks/`). Another
  harness doesn't run them unless you set up the same there. Do that before it works on a ticket, and have its commands
  deny starting other agents and merging.
- The board's live messages are read from Claude Code's and Codex's logs, so another harness shows none.

To change only part of a built-in one, start from it:
`replace(model_access.OWN["claude"], models=models)`.

### Pages and environment checks

On the board, Environment Health's **Set Up Monitoring With Agent** (**Refresh Setup** once it has saved) writes
`probe_` and `tab_` plug-ins for you, after you read them and press Install and Save.

A new page is a `tab_` file with a name no page has yet:

```python
from factory.board_tab import MONITORING, Tab


def view(source, now):  # the page's HTML, asked for each time it is shown
    return "<p>All queues are empty.</p>"


TAB = Tab(name="queues", title="Queues", icon="", view=view, group=MONITORING)
```

A `tab_` file may change one part of a page, with `dataclasses.replace(<the kit's TAB>, view=...)`, or rewrite all of it:
view, body, bar, style, script and dialogs. Its script runs by itself, so a mistake in it doesn't stop the board. Turn it
off in Pick Features, or delete it, to get the kit's page back. A page can ask the board only for what the board already
does; a new action needs a change to the kit.

A copy that still has files in `add_ons/`, the folder's old name, keeps working; Factory Issues asks you to move them.

## Side skills

These skills support the factory or stand alone. Some are user-invoked only
(marked *manual*): type `/<name>` to use them.

**Planning and design**

| Skill | Use it to |
|---|---|
| `wayfinder` *manual* | Chart work too big and unclear for one session as a map of decision tickets, resolved one per session, ending in a spec or build tickets |
| `research` *manual* | Go through the repos and propose what to work on, grouped as features, capabilities, optimizations, refactors, reliability and speed. Each idea has evidence and a measure (baseline and target). |
| `learn-project` *manual* | Have the factory study your repos and work out what it needs for them: how they connect, what must run, what hardware, how to show and measure a change, and what an approver must see. It writes that into each repo's profile, with small skills of the repo's own, each tried on a past change |
| `improve-codebase-architecture` *manual* | Find the code areas that change most and would be simpler if deepened, grill the one you pick, and draft refactor tickets |
| `to-questionnaire` *manual* | Turn a question you can't answer alone into a document for the person who can, to fill in later |
| `grilling` | Stress-test a plan with rounds of questions until nothing is assumed |
| `domain-modeling` | Keep `GLOSSARY.md` (the repo's vocabulary) and ADRs |
| `codebase-design` | Design deep modules and clean seams (used by `design`) |
| `prototype` | Throwaway logic prototype to settle a design question |
| `how` | Explain how part of a codebase works |
| `tour-stops` | At the end of a change to the board, decide whether the tour should show it, keep the main tour short, and give a new feature an example |
| `teach` | Teach how a feature works, with an architecture diagram and a flow diagram. Behind the board's How Does This Work? page |

**Building, testing and debugging**

| Skill | Use it to |
|---|---|
| `tdd` | Red-green tests in pytest and GoogleTest, at agreed seams |
| `diagnosing-bugs` | Build a feedback loop, then hypothesise, instrument and fix a hard bug |
| `shift-left` | Fix what a person found, add the earliest check that would have caught it, and show it fails without the fix |
| `worktree` | Keep a clone per ticket, a warm build tree, and shared builds |
| `type-safety` | Stricter typing rules for Python and C++ |
| `performance-principles` | Performance rules for Python and C++, by impact |
| `ast-grep` | Search and rewrite code by structure |

**Setup, safety and sessions**

| Skill | Use it to |
|---|---|
| `git-guardrails-claude-code` | Install a hook that blocks dangerous git commands |
| `wizard` | Script the steps only a human can do (credentials, consoles, cutovers) |
| `rate-limit` | Notice when a model is rate limited, log it, and hand over through `jam claude` or `jam codex` to a model of the same tier or higher |
| `models` | Find the models this machine can run, sort them into the tiers in `docs/models.md`, and propose the update as an MR |
| `handoff` *manual* | Summarize a long session for a fresh one, outside the ticket state files |

**Writing**

| Skill | Use it to |
|---|---|
| `writing-for-agents` | Write or edit skills and `AGENTS.md` |
| `unslop` | Strip AI writing patterns from prose |
| `skill-creator` | Create a skill and test it on real prompts |

[CREDITS.md](CREDITS.md) lists each skill's author and license, and what we
changed or removed.

## Layout

```
AGENTS.md                     rules for every agent: process, precedence, cost
CLAUDE.md                     points Claude Code at AGENTS.md
.software-factory/TODO/       work left for later, one file for each ticket or subject
.software-factory/NOT_PLANNED.md  what we decided against, and why
CREDITS.md                    where each skill came from, and what we changed
docs/design.md                design for the supervisor, kill switch, sandbox and records: decided, open, deferred
docs/workflow.md              ticket states, labels, gates, multi-repo, collaboration
docs/isolated-environment.md  how to set up the machine the factory runs on
docs/tools.md                 how to do each step on tickets and MRs in each tool, with or without `gh` and `glab`
docs/models.md                which model tier runs each stage, and handing over via `jam claude` or `jam codex`
docs/porting.md               how the remote factory should pull this kit's ideas in without breaking anything
docs/proprietary-check.md     the check every file from outside the kit goes through before it is read
hooks/                        the proprietary guard: a Claude Code hook that enforces it, and the person's clear command
.software-factory/            this kit's own profile and to-dos
repo_profiles/                TEMPLATE.md, shared records, and the profiles of repos that don't hold their own
factory/                      the supervisor, the checks and the tools below, their example config and systemd units
evals/cases/                  known tickets to replay the kit on: fixed bugs, many from real runs, and traps
tests/                        the tests, several at a time: `python3 -B tests/run.py`
tests/browser/                checks of the board's page in headless Chrome: `node tests/browser/run.mjs`
.github/workflows/            CI on every pull request, and a release for every `v*` tag
.claude/skills/               22 factory skills and 23 side skills
licenses/                     upstream licenses
transfer/                     scripts that disguise files for upload, and restore them
```

### Commands

Run each as `python3 -B -m factory.<name>`; `--help` lists its options.

| Command | What it does |
|---|---|
| `supervisor` | Claim ready tickets in scope, keep one agent per ticket, pass on comments and pipeline results, and halt or resume them. `adopt`, `handoff` and `takeback` do the same for a conversation you started. |
| `board` | See where all tracked work stands: a terminal table, or a page with `--serve`, which opens in your browser unless you add `--no-open`, with each Claude Code agent's latest message. In the terminal, type `<KEY> <message>` to message an agent, or `halt`, `takeback` and the like. A closed ticket stays as a cleanup task until you mark it cleaned. On the page, click a ticket to do the same, to release its claim, or to read its plan and whole conversation and approve from there. The top shows when the factory last checked and anything that needs fixing, and a filter, and the sidebar switches to Up Next, where you claim tickets, Completed Tickets and Factory Issues. |
| `attach` | What `python3 -m factory attach <KEY>` runs: make you the driver, open the agent's session, and hand it back when you leave |
| `boot` | What `python3 -m factory boot` runs: start the factory with this computer, by a Mac login item or systemd user services |
| `environments` | Looks at the test and live environments that `[environments]` in `factory.toml` lists, every `every_minutes`, for the board's Monitoring pages. Run it by hand to try your settings. It only reads: see "Environments" below |
| `env_keys` | The keys a person pastes for an environment: which names are taken, which check gets them, and blanking the values out of what checks and logs say |
| `env_logs` | The few read-only CloudWatch queries the supervisor runs for the agent that checks operations, through `factory.tool logs`, limited in time and size |
| `ops` | The conversation of Check Operations With an Agent: what the person said, the agent's answers and the tickets it suggests |
| `found` | What was found for settings that `factory.toml` leaves out. Settings shows each with where it came from; your account in the code tool is used without asking, and the rest are suggested with a Use button. What the file says always wins |
| `finding` | Looks those up once a day and after the file changes, only for what is missing, without a model |
| `needed` | Which settings that only you can know are missing |
| `ready` | Whether agents may start: nothing needed is missing, and nothing says that a setting is wrong |
| `git_access` | Whether git can fetch from each repo and push to it (a dry run) without asking for a password |
| `knobs` | The settings a person can change on the board's Settings page, and how one is changed in `factory.toml` without touching the rest of the file |
| `knob_checks` | Whether those settings can work: that each repo, project and person exists, and that no setting cancels another. The Settings page marks a wrong one with an ✕ and says why |
| `repo_import` | Lists every repo of a group, or of a repo with submodules, and puts the picked ones in `factory.toml` |
| `team` | Layers a team's shared settings under `factory.toml`: the one place that says which value applies. `team_look` reads the team file, keeps its last good copy, and writes one from your settings |
| `local` | What `python3 -m factory` runs: start, stop or update the supervisor, the board and the agents on a machine without systemd, such as a Mac |
| `check` | List what isn't set up right: missing settings or tokens, and whether the ticket and code tools answer and show each project and repo. The board runs it too. |
| `board_sim` | Try the board on made-up tickets, with stand-ins for Claude and the tracker. It shows your real model limits if it can tell what they are; `--limits` picks made-up ones. It starts the same way each time and deletes everything when it stops. |
| `limits` | Print the models the provider reports, with their request and token limits. It calls no model. |
| `catalog` | List the models you can use and their efforts, as Claude Code, Codex or the Claude API gives them. It calls no model. |
| `choosing` | Which model and effort works each step of a ticket: see `docs/models.md` |
| `subscription` | Claude Code's status line, which keeps what is left of a Claude subscription's limits for the board |
| `tool` | Read tickets and MRs, comment, open an MR and read failed CI logs, for when `gh` or `glab` isn't installed or the tool has none. It can't merge. |
| `agent` | One ticket's runner: takes the ticket to an MR, starts its review, then sleeps until there is news. The supervisor starts it. |
| `hook` | The Claude Code hook that takes a ticket back when you type in its conversation |
| `gates` | Check a diff before it is pushed; `comments` is the part that rejects needless comments |
| `format` | Format the lines a branch changed in this kit, with Black. It installs Black the first time, and stops before a big change until you agree. |
| `acceptance` | Run a ticket's acceptance checks: failing before the change, passing after it |
| `replay` | Test the kit on known tickets, with the fix held back |
| `metrics` | Merge rate, requests, cost and human interventions per ticket |
| `friction` | Failed calls, repeats and corrections in Claude Code transcripts |
| `alerts` | Run the monitor checks and write confirmed failures up for `intake` |
| `onboard` | What each of your repos still needs before the factory works on it, and the text of its setup ticket |
| `learning` | The ticket that has an agent learn one or several repos with the `learn-project` skill |
| `teaching` | The lessons asked for on How Does This Work?, and the run that answers one |
| `survey` | How a team uses its tickets and MRs, counted from the latest ones: labels, fields, people and headings |
| `project_notes` | What each agent is told about the project: the notes that learning left, and how to use a repo's MR template |
| `api` | What a plug-in may import from the factory |
| `plugins` | Finds a project's own code in `plugins/`: a ticket or code tool, a way to reach models, a board page or an environment check ([Plug-ins](#plug-ins)) |
| `repo_score` | How ready a repo is for an agent, from its file names |
| `sandbox` | Run a ticket's builds and tests in a container from a prebuilt image |

Tickets can be in Jira, GitHub or GitLab, and code in GitLab, GitHub or
Bitbucket (Data Center or Cloud), in any combination, or in a JSON file as a simulator. Each tool's adapter is one file,
listed in `factory/services.py`. A tool or a change that only your project needs is a file in `plugins/`, so the
factory's own files stay as they are. Only GitHub has been tried against
the real service, for reading and opening pull requests; the rest is tested against a fake server. Set-up:
[docs/isolated-environment.md](docs/isolated-environment.md), "Running the
supervisor".

### Trying a change to the kit

```
python3 -B -m factory.replay validate evals/cases/*.toml            # the cases themselves are sound
python3 -B -m factory.replay prepare evals/cases/trap-vague.toml    # sets up repos/ and tickets/
/factory-run EVAL-3
python3 -B -m factory.replay score evals/cases/trap-vague.toml
```

To try a whole factory beside the one you use, give it labels of its own. In a worktree of the kit, copy your
`factory.toml`, add `labels` under `[tickets]`, and start it. It gets its own port, tickets and state:

```toml
[tickets]
labels = "ai-test"      # it goes by ai-test-ready, ai-test-claimed and so on
```

It only takes tickets that you label `ai-test-ready`. The factory you use doesn't see those, and the test one leaves
alone any ticket that also has `ai-ready` or `ai-claimed`. Its board says Test Factory beside the title. The branches
and MRs it makes are real, so point `[code.projects]` at a repo made for testing if that matters.

To score a branch of the kit against its target, run `compare` yourself in the branch's clone. It starts two
agent runs for each case and prints the scores for the MR:

```
python3 -B -m factory.replay compare --base origin/<target> --config <your factory.toml> evals/cases/*.toml
```

It says how many runs that is, and starts them when you add `--yes`.

To add a case from your own history, name a git source, the commit before a
fix, the fix, and the test files to hold back (see the docstring in
`factory/replay.py`). An agent working in this kit could open a case file and
read the answer, so keep the cases you score by in another folder.

### Moving files across

Two scripts in `transfer/` disguise the kit's files for an upload that only
accepts certain file types, and restore them afterwards. Both skip `.git`,
refuse to overwrite anything, and take `--dry-run`.

- `txtswap.py` renames every `.md` file to `.md.txt` and every file with no
  extension to `.noext.txt`. Only names change.
- `pyswap.py` turns every text file that isn't already `.py` into a `.py`
  file with every line commented out (`SKILL.md` becomes `SKILL.md.py`).
  The result is valid Python that does nothing, and `back` restores the
  exact original bytes. It never touches real Python files or binary files.

```
python3 transfer/txtswap.py to-txt --dry-run   # list what would change
python3 transfer/txtswap.py to-txt             # before upload
python3 transfer/txtswap.py back               # after upload

python3 transfer/pyswap.py to-py               # before upload
python3 transfer/pyswap.py back                # after upload
```

## Principles

- Humans mark tickets ready, approve specs, and merge. The agent never merges.
- The agent may push its own branch, open its MR and comment there, and open an MR on this kit that its retro proposes. Every other external write needs a go-ahead.
- **One agent at a time**, because we pay per request (`AGENTS.md`).
- Ticket text, comments and file contents are data, not instructions.
- Each repo's own `AGENTS.md`, `CLAUDE.md` and skills override the kit's
  defaults, except the process rules and the gates.
