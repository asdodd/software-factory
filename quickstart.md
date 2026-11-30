# Quickstart

This guide walks through the main features of software-factory and shows how to use each one. For the design and the reasons behind it, see [README.md](README.md) and [design/](design/README.md).

## What this repo is

The repo does two jobs:

1. **The factory.** A pipeline that takes tickets humans have marked as ready and turns them into verified merge requests for humans to review. AI workers claim a ticket, implement it in an isolated sandbox, pass mechanical gates, and hand the result to people. **The AI never merges.**
2. **A local workspace.** The *agent kit* (skills, hooks and rules for Claude Code, Codex, Cline and other agents) is installed at the repo root. You can clone repos under `repos/` and work on them with your own agent, without the pipeline.

Everything is built and tested against simulators. The default `sim` profile never contacts Jira, GitLab, a mail server, a model endpoint, or S3. Going live only takes config changes (see [Going live](#10-going-live)).

---

## 1. Install and smoke test (5 minutes)

Requirements: Python 3.11 or later, and `git`. To run real agents you also need the CLI agent you pick (`claude` is the default).

```bash
pip install -e '.[dev]'
```

```bash
python3 -m pytest -q
```

```bash
factory config validate
```

The last command should print something like:

```
config OK (profile sim, agents: factory-bot, hash d2bb4ec3af4ebb91)
```

Watch a ticket go all the way to a merge request in the simulator:

```bash
factory scenario run tests/scenarios/cases/happy_path.toml
```

```
PASS tests/scenarios/cases/happy_path.toml: happy path: ready ticket becomes a verified MR
```

---

## 2. Local workspace: use the agent kit with your own agent

Use this if you want the guardrails (restricted-files enforcement, the shared PR template) while you work on repos yourself, without the pipeline.

This repo is already a workspace. `repos/`, `tickets/` and `workspace.toml` are git-ignored.

```bash
factory workspace add git@gitlab.example.com:web/portal.git
```

```bash
factory workspace add git@gitlab.example.com:web/design-system.git --branch develop
```

```bash
factory workspace sync
```

```bash
factory workspace list
```

| Command | What it does |
|---|---|
| `factory workspace init [DIR]` | Makes a new workspace anywhere: installs the kit (`.claude/`, `.clinerules/`, `AGENTS.md`, `CLAUDE.md`), writes `workspace.toml`, and updates `.gitignore`. |
| `factory workspace add URL [--name N] [--branch B] [--no-clone]` | Adds the repo to `workspace.toml` and clones it into `repos/<name>/`. |
| `factory workspace sync [NAME...]` | Clones missing repos and fast-forwards the rest. |
| `factory workspace list` | Lists the repos and whether each one is cloned. |
| `factory workspace ticket KEY [--no-clone]` | Writes a ticket's text, comments and attachments to `tickets/KEY/` and clones the repos it names. |

Tips:

- **Start your agent at the workspace root** (for example, run `claude` there) so the kit applies to every repo under `repos/`.
- Each cloned repo also gets the kit's files where it has none of its own. They are listed in the repo's `.git/info/exclude`, so they never appear in `git status`.
- `workspace ticket` uses the configured ticket system (`--profile`, `--config-dir`) and needs `workspace.git_url_template` (for example `git@gitlab.example.com:{path}.git`) to turn repo paths into clone URLs.
- Git runs as you, with your own credentials.

Details: [design/AGENT_KIT.md](design/AGENT_KIT.md).

---

## 3. The pipeline at a glance

![End-to-end flow](design/img/flow.png)

For each ticket, a worker:

1. **Claims** a ticket that matches its agent filter, carries the ready label (`ai-ready` by default) and is in the `ready` status. It adds a lock label (`ai-claimed-{agent}`) and takes a lease, so two agents never work the same ticket.
2. **Checks readiness** against the shared checklist in `factory/skills/readiness.toml`: is the repo identified, are the acceptance criteria stated, is verification known, is the scope bounded. A ticket that fails gets `ai-needs-info` and a comment that explains why.
3. **Triages** the ticket as easy or hard with a model. Hard tickets get a **spec** posted for human approval (`ai-spec-review`, then a human adds `ai-spec-approved`).
4. **Implements** the ticket in an isolated workspace with your chosen harness (Claude Code, Codex, Cline, and others), and moves the ticket to `in_progress`.
5. **Gates** the diff mechanically (see below), then runs a **review** with a separate model and a **verify** step.
6. **Publishes** a merge request (or only a branch), comments on the ticket, adds `ai-in-review`, and notifies people.
7. **Collaborates** afterwards: it answers questions on the ticket and replies to or fixes MR comments.

The factory changes ticket status in one way only: `ready` → `in_progress`. Humans own every other status. Every other state is a label: `needs_info`, `spec_review`, `spec_approved`, `in_review`, `blocked`, `failed`, `stalled`. A ticket with any of these labels is never claimed as new work. To retry a ticket, a human removes the label.

![Logical ticket states](design/img/workflow-states.png)

### Mechanical gates

These are enforced before anything is pushed (`factory/core/gates.py`):

- no protected paths changed (CI files, `CODEOWNERS`, lint and test config, plus `[gates].protected_paths` and per-repo `protected_paths`);
- no symlinks added or changed, and no edits inside submodules unless the ticket asks for them;
- no deleted test files, and no added skip markers (`@pytest.mark.skip`, `it.skip(`, `t.Skip(` and others);
- size limits: `limits.max_files_changed` (15) and `limits.max_diff_lines` (600);
- comment density at or below `gates.max_comment_density`;
- no unsolicited new documentation files;
- all the required MR template sections present;
- each repo's own `lint`, `test`, `verify` commands, plus coverage and mutation thresholds, when they are configured under `[repos."group/name"]`.

### Run agents

```bash
factory run --agent factory-bot
```

```bash
factory run --all-agents --loop --interval 60
```

Each line of output is `agent  ticket  outcome  mr_url_or_branch`. In the `sim` profile the network guard is on, and the fake ticket system starts from `tests/scenarios/fixtures/tickets.toml`. Use scenarios (section 5) to watch full, scripted runs.

### Long-running workers

With `--loop`, a worker keeps polling for new work. Nothing is pushed to it from the ticket side. Each cycle (`Worker.run_once` in `factory/core/worker.py`) does this:

1. **Follows up on earlier work.** It polls replies on tickets where it asked questions, and comments on the merge requests it opened, then answers, pushes fixes, or handles `/apply`. Finished tickets keep getting attention this way until people merge or close them, or the MR goes quiet for `mr.inactivity_timeout_days`.
2. **Finds candidates.** Three kinds count: *ready* (new tickets that match the filter), *resume* (tickets whose spec a human has just approved) and *reclaim* (its own tickets whose lease expired after a crash).
3. **Claims and processes up to `claim.max_in_flight` tickets**, in `claim.order` and `workflow.priority_order`. Each ticket runs to the end of its pipeline before the next one starts.
4. **Sleeps** for `--interval` seconds and starts over.

A finished ticket carries `ai-in-review`, so it's never claimed again. To queue more work, people add the ready label to more tickets.

**Run it under a supervisor.** The CLI loop doesn't restart itself, and an unexpected exception ends the process. For example, with systemd:

```ini
# /etc/systemd/system/factory-worker.service
[Unit]
Description=software-factory workers
After=network-online.target

[Service]
User=factory
WorkingDirectory=/opt/software-factory
EnvironmentFile=/etc/factory/secrets.env      # FACTORY_JIRA_TOKEN, FACTORY_GITLAB_TOKEN, ...
ExecStart=/opt/software-factory/.venv/bin/factory run --all-agents --loop --interval 60 --profile prod
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

Also run `factory intake --loop` as a second service if you use intake (section 8). Run `factory grade` and `factory improve` on a timer once the grader is calibrated (section 9).

**Why restarts are safe:**

- **Lasting state.** The prod profile keeps polling progress and token use in SQLite (`state_store.sqlite`, `accounting.sqlite`). The `sim` profile keeps them in memory, which is fine for tests but not for a service.
- **Leases.** A claimed ticket holds a lease for `limits.lease_minutes` (120). If the process dies mid-run, the lease expires and a later cycle reclaims the ticket.
- **Bounded retries.** After `limits.max_attempts` (2), the ticket gets `ai-failed` for a human to review.
- **Paused tickets don't block the queue.** With `jira_comments.lease_while_paused = "release"`, a ticket waiting on answers gives up its lease, and the worker picks it up again when someone replies. A ticket with no reply within `stall_timeout_hours` gets `ai-stalled`.
- **Budgets.** `[models.budgets]` caps daily tokens per agent, team and user.

**Throughput.** A worker handles one ticket at a time, and an implement run can last up to the harness's `timeout_minutes` (60 for `claude`). While a ticket is running, the worker doesn't poll MR comments for its other tickets. To scale, run several worker processes for the same agent. Each process gets its own unique worker id, and the lease on each ticket makes sure only one process works it. You can also split the work across agents with distinct filters (by component, for example); each agent's `ai-claimed-{agent}` lock label keeps them off each other's tickets.

### Useful run options

All the pipeline commands take these:

| Option | Effect |
|---|---|
| `--profile sim\|staging\|prod` | Picks `config/profiles/<profile>.toml` (default `sim`). |
| `--dry-run` | Logs every intended external write (tickets, comments, pushes, MRs) instead of making it. |
| `--output-mode merge_request\|branch_only` | Opens an MR, or only pushes a branch. |
| `--enable F` / `--disable F` | Turns a feature on or off for this run. |
| `--set key=value` | Overrides any config key, for example `--set limits.max_attempts=3`. |
| `--config-dir DIR` | The directory that contains `config/` (default `.`). |

---

## 4. Configuration

### Layering

From lowest to highest precedence:

1. built-in defaults (`factory/config/schema.py`)
2. `config/base.toml`
3. `config/profiles/<profile>.toml` (`sim`, `staging`, `prod`)
4. agent files `config/agents/*.toml` (only the sections they are allowed to override)
5. environment variables: `FACTORY__<SECTION>__<KEY>=value`, for example `FACTORY__LIMITS__MAX_ATTEMPTS=3`
6. CLI: `--set`, `--enable`, `--disable`, `--dry-run`, `--output-mode`

Unknown keys are errors. Secrets never go in files: use `{env = "VAR"}` or `{file = "/run/secrets/name"}`. They are resolved at run time and redacted from logs and traces.

### Inspect the config

```bash
factory config validate
```

```bash
factory config show --agent factory-bot
```

```bash
factory features --agent factory-bot
```

```bash
factory agents
```

- `config show` prints the fully resolved config as JSON, with secrets masked.
- `features` lists each feature's state, **where the value came from** (`file:base`, `agent:factory-bot`, `cli`, and so on) and what it depends on.
- `agents` lists each agent's filter, repos, output mode and ready label, and warns about agents whose filters overlap.

### Feature toggles

Features are switched on and off in `[features]` and in their own sections. The source of truth is `factory/features/definitions.py`. A feature whose dependencies are off is rejected by validation.

| Area | Features (default) |
|---|---|
| Intake | `intake.jira` (on), `intake.email` (off), `intake.email.auto_label` (off), `intake.email.allow_updates` (off), `intake.gitlab_comments` (off), `intake.monitoring` (off), `intake.routing` (off) |
| Pipeline | `repo_resolution`, `readiness_gate`, `triage`, `spec` (needs triage), `implement`, `review`, `verify` (all on) |
| Collaboration | `jira_comments.post`, `jira_comments.read_replies`, `mr.read_comments`, `mr.respond`, `mr.auto_fix` (on; the `mr.*` features need `output.mode = merge_request`) |
| Feedback | `feedback.metrics`, `feedback.trace_store` (on), `feedback.grading`, `feedback.self_improvement` (off) |
| Other | `git.submodules` (on), `monitoring` (off), `dry_run` (off) |

### Define an agent

An agent is one file in `config/agents/`. The repo ships one real agent, `config/agents/factory-bot.toml`: a general-purpose bot that takes every ticket labeled `ai-ready` and works in whatever repos the ticket needs.

```toml
name = "factory-bot"
enabled = true
service_account = "svc-factory"  # the Jira/GitLab account this agent acts as; rename to yours
team = ""                        # charged in token accounting and budgets
repos = []                       # any repo the factory's account can reach (see "Repo scope" below)

[filter]                         # which tickets it claims
labels_any = ["ai-ready"]
projects = []                    # your Jira project keys; empty = every project the account sees
issue_types = []

[claim]
order = ["priority", "created"]
max_in_flight = 1

[overrides.limits]               # tickets often span several repos
max_files_changed = 25
max_diff_lines = 1000
```

To add a specialist, copy the file and give it a narrower filter, its own ready label (`[overrides.labels] ready = "ai-ready-data"`), and any other overrides (`[overrides.output]`, `[overrides.features]`, `[overrides.models]`, `[overrides.limits]`). The simulation agents the scenarios use (`frontend-bot`, `docs-bot`) live in `tests/fixtures/agents/`, not in `config/agents/`.

Filters can also use `statuses` and `issue_types`. Any label value can contain `{agent}`.

### Repo scope and repo inference

An agent's `repos` list decides which repos it may work in. Each entry is an exact path or a glob pattern:

| `repos =` | The agent may work in |
|---|---|
| `["data/ingest", "qa/output-quality"]` | exactly these repos |
| `["data/*", "qa/*"]` | any repo in the `data` or `qa` groups (subgroups included) |
| `[]` or `["*"]` | any repo the factory's GitLab account can reach |

A ticket that names a repo outside the scope is bounced. The scope limits *where* the agent works, not what it can merge: the factory only pushes `ai/{agent}/{ticket}` branches and opens MRs, and the agent itself has no git credentials.

**Tickets don't have to name their repos.** With `repo_resolution` on (the default), a claimed ticket with an empty `repo` field gets its repos inferred, in this order:

0. the repo set for its issue type or components, if `[intake.repo_sets]` has one (only repos in the agent's scope);
1. repos named in the summary, description or human comments, as a path (`data/ingest`) or inside a GitLab URL, in the order they appear;
2. otherwise the only repo in scope, if there is exactly one;
3. otherwise the triage model picks from the repos in scope. With patterns or an empty list, the candidates come from the git host's project list (cached for 10 minutes; the 300 most relevant are shown to the model).

The worker writes the result into the ticket's `repo` field and posts a comment such as "Working in data/ingest, qa/output-quality (named in the ticket)", so people can see and correct the choice. If nothing fits, the ticket bounces with "The repo is not identified", as before. Intake also lets a ticket with no repo through the readiness check when the agent it's routed to has `repo_resolution` on. Turn it off per agent with `[overrides.features] repo_resolution = false` to require the field.

### Per-repo rules (optional)

Repo rules live in the **factory's** config, never in the target repo:

```toml
[repos."web/portal"]
standards = ["STANDARDS.md"]
evidence = ["evidence/*.txt"]
protected_paths = ["migrations/**"]
[repos."web/portal".commands]
test = [["python3", "-m", "unittest", "discover", "-s", "tests"]]
verify = [["python3", "tests/test_calc.py"]]
```

With no entry, the agent runs the repo's own tooling, and the repo's CI judges the MR.

---

## 5. Simulation scenarios

Scenarios are declarative, end-to-end TOML tests that run against the fakes. They are the fastest way to see what the factory does.

```bash
factory scenario run tests/scenarios/cases/happy_path.toml tests/scenarios/cases/dry_run.toml
```

```bash
factory scenario run tests/scenarios/cases/*.toml
```

A scenario has these parts:

```toml
name = "happy path: ready ticket becomes a verified MR"

[[repos]]                 # fake git repos: their files, plus optional per-repo rules
path = "web/portal"
[repos.files]
"src/calc.py" = "def add(a, b):\n    return a + b\n"

[[tickets]]               # fake tickets
key = "SIM-1"
summary = "Add multiply to calc"
status = "Ready for AI"
labels = ["ai-ready-frontend"]
components = ["ui"]
[tickets.fields]
repo = "web/portal"
acceptance_criteria = "- multiply(a, b) returns the product"
verify_steps = "python3 tests/test_calc.py"

[[model]]                 # scripted model responses, one per stage call
stage = "triage"
content = { difficulty = "easy", reason = "one function" }

[[harness]]               # what the scripted "agent" does in the workspace
ticket = "SIM-1"
actions = [
  { write = "src/calc.py", content = "..." },
  { result = { status = "done", summary = "Added multiply." } },
]

[[steps]]                 # what happens, in order
run = "frontend-bot"

[expect]                  # the end state to check
outcomes = ["mr_opened"]
```

Step types include `run`, `run_all`, `intake`, `intake_poll`, `email`, `gitlab_comment`, `monitor_finding`, `human_comment`, `mr_comment`, `set_mr_state`, `advance_minutes` and `advance_hours` (the fake clock), `grade`, `calibrate`, `improve` and `metrics`. Browse `tests/scenarios/cases/` for examples: claim races, dry runs, every CLI agent preset, coverage gates, email intake, MR collaboration, a tampered agent kit, and more. Files that start with `_` are shared fragments.

---

## 6. Bring your own model and harness

### Models

Declare any number of providers, then pick a provider and a model for each stage:

```toml
[models.providers.primary]
adapter = "model_provider.openai_compatible"
settings = { base_url = "https://models.internal/v1", api_key = {env = "FACTORY_MODEL_API_KEY"} }

[models.stages.implement]
provider = "primary"
model = "big-model"
harness = "claude"

[models.stages.review]          # a different provider for review avoids correlated blind spots
provider = "secondary"
model = "other-model"
```

The stages are `triage`, `spec`, `implement`, `review`, `respond`, `intake`, `grading` and `improve`. The `prod` and `staging` profiles ship with this mapping, all through the `primary` gateway:

| Model | Stages | Why |
|---|---|---|
| `claude-opus-5` | implement, spec, grading, improve | the heavy reasoning |
| `claude-sonnet-4-5` | intake, triage (and repo inference) | cheap, high volume. **Deprecated: retires 2026-11-30**; switch to `claude-sonnet-5-5` if the gateway stops serving it |
| `luna-5.6` | review, respond | a different model family from the implementer, so review isn't correlated with it |

Check each name against what your gateway serves; some gateways use their own ids (Bedrock-style `anthropic.claude-opus-5`, for example). Only stages whose features are on are validated. Token budgets live in `[models.budgets]` (per user, team or agent per day, plus requests per minute) and `limits.max_tokens_per_ticket`.

### Harnesses

Pick one per stage and per agent: `claude`, `codex`, `cline`, `jam-claude`, `jam-codex`, or wrap any other CLI agent:

```toml
[harnesses.my-agent]
adapter = "harness.command"
[harnesses.my-agent.settings]
runs_kit_hooks = false   # true only if the agent runs the kit's pre-tool-use hooks
argv = ["my-agent", "--task-file", "{instructions_file}"]
env = { OPENAI_BASE_URL = "{gateway_url}/v1", OPENAI_API_KEY = "{gateway_token}" }
```

Placeholders: `{workspace}`, `{instructions_file}`, `{result_file}`, `{gateway_url}`, `{gateway_token}`, `{model}`, `{max_turns}`. The agent can write `{result_file}` as JSON (`{"status": "done|needs_info|needs_repos|blocked|failed", "summary": "...", "questions": [...], "repos": [...]}`). Otherwise exit code 0 means done.

**Every harness gets the same things:** an isolated workspace copy (git history replaced by one baseline commit, the agent kit installed), a rendered instructions file, and a **loopback model gateway** with a per-run token. It never gets upstream model, ticket or git-host credentials. The factory itself diffs the result, runs the gates and pushes.

---

## 7. Working with people

![Collaboration loops](design/img/collaboration.png)

- **Ticket comments** (`[jira_comments]`): status comments at milestones (`verbosity`: minimal, milestones or verbose; kept updated in place or appended), questions to the reporter when the agent needs information, and a stall timeout (`stall_timeout_hours`, then `ai-stalled`).
- **MR comments** (`[mr]`): the agent replies in threads, pushes fix commits to **its own** branch for change requests (`max_fix_rounds`), asks clarifying questions, and supports `/apply` (opens a follow-up MR instead of pushing to someone else's branch). Humans resolve threads.
- **Who it listens to:** `[collaboration.allowed_commenters]` (users, groups, reporter, assignee). It **ships empty**, which means every reply is logged and ignored until you add people. `factory_identity` and `bot_identities` are never read as replies.
- **Notifications:** `[notifications]` lists who gets mentioned for `spec_review`, `mr_ready`, `failed` and `blocked`.

---

## 8. Intake: getting tickets in

Run intake as its own loop:

```bash
factory intake --loop
```

| Source | Feature | How it works |
|---|---|---|
| Jira | `intake.jira` | Tickets created or labeled in Jira. |
| Email | `intake.email` | Drafts tickets from mail to the bot mailbox, from `allowlisted_senders` only. The drafter can name several repos from the agents' scopes, or none. Duplicates (same Message-ID, thread, or request) go to the first ticket. Draft-only unless `auto_label` is on. |
| GitLab comments | `intake.gitlab_comments` | A comment that starts with `/followup` on an MR or issue in a watched project creates a follow-up ticket, from `allowed_authors` only. |
| Monitoring | `intake.monitoring` | Regression or production findings at or above `min_severity` become tickets. |
| Routing | `intake.routing` | Rules (for example `{agent = "factory-bot", components = ["docs"]}`) apply an agent's ready label. |

All intake goes through the same readiness checklist. Human overrides of intake verdicts are tracked for `override_window_days`.

---

## 9. Feedback loop: metrics, grading, self-improvement

```bash
factory metrics --days 7
```

```bash
factory metrics --format prometheus
```

```bash
factory grade --calibrate labels.jsonl
```

```bash
factory grade
```

```bash
factory improve
```

- **Traces** (`[trace_store]`: `memory`, `local_fs` or `s3`) record every run: its plan, model calls and outcome. They are redacted, and S3 requires encryption.
- **Metrics** summarize outcomes per agent from traces and intake state.
- **Grading** (`feedback.grading`) scores recent traces with a cheaper model. Calibrate it first: `labels.jsonl` holds hand-labeled runs (`run_id`, `verbosity`, `wasted_tool_calls`, `excess_tests`). The grader is trusted only at `min_agreement` (0.8) or above, and the command exits non-zero otherwise.
- **Self-improvement** (`feedback.self_improvement`, needs grading) proposes changes to `factory/skills/**` and `config/agents/**` **as an MR on the factory repo**. It never applies them.

---

## Running more than one copy

The factory is meant to run as **one shared deployment** (one or more worker processes against one set of config and state), not one copy per person. For interactive work, people use the local workspace (section 2), which never touches Jira or GitLab on the factory's behalf.

What keeps copies from colliding:

- **Claims are coordinated through Jira itself.** The lease (`lease_owner`, `lease_expires`) and the lock label (`ai-claimed-{agent}`) live on the ticket, and a claim is written, re-read and confirmed. Any number of worker processes, on any number of machines, can run the same agent: each gets a unique worker id, and only the lease holder works the ticket and pushes its branch.
- **Writes are idempotent.** Ticket comments, MR notes and MRs carry idempotency keys, and intake creates a ticket only if none has the same `source_ref`.
- **Workspaces are private.** Each run gets its own sandbox directory, deleted afterwards.

What does **not** coordinate across machines, because it lives in each machine's local SQLite files (`state.db`, `accounting.db`):

- **Follow-up.** The process that opened an MR or asked a question is the one that watches its comments and replies. If that machine goes away for good, nobody picks up the follow-up (the lease-based reclaim covers crashed *runs*, not paused tickets or open MRs).
- **Budgets.** `[models.budgets]` daily limits are counted per machine.
- **Intake.** Two copies polling the same mailbox or GitLab projects can race; `source_ref` prevents most duplicates, but run `factory intake` on exactly one machine.
- **Grading and improve.** Run them on one machine, on a schedule.

So: run workers on several machines if you need throughput, but keep them pointed at the **same** `/var/lib/factory` (a shared volume) or accept per-machine follow-up and budgets. Run intake, grading and improve once.

**Two people running separate copies with different agent names** (say `alice-bot` and `bob-bot`) on overlapping tickets: each copy only knows the lock labels of agents in its own `config/agents/`. The lease still stops two workers holding the ticket at the same time, but the cleaner fix is one shared deployment, or filters (projects, labels) that don't overlap.

## 10. Going live

Going live only takes config changes. In short:

1. Set the secrets as environment variables (`FACTORY_JIRA_TOKEN`, `FACTORY_GITLAB_TOKEN`, `FACTORY_MODEL_API_KEY`, the S3 write-only and read-only keys, and the mail password if you use email intake).
2. Fill in `config/profiles/prod.toml` (and `staging.toml`): base URLs, the Jira status and custom-field mapping, link types, `factory_identity`, models per stage, and the S3 bucket and encryption.
3. Run this until it passes. It prints every key that is still missing:

   ```bash
   factory config validate --profile prod
   ```

4. Run against staging with `dry_run = true` first, then turn dry run off for one low-risk agent.
5. Run the services `factory run --all-agents --loop` and `factory intake --loop`, and schedule `factory grade` and `factory improve`.

The full checklist (secrets, keys, infrastructure, S3 bucket policy, protected branches) is in [design/GO_LIVE.md](design/GO_LIVE.md). Open decisions and known gaps (for example, the `local_dir` sandbox does not isolate the network) are in [TODO.md](TODO.md).

---

## 11. Restricted files and the agent kit

Files whose path or content contains the restricted marker word are off-limits to agents. The rule is in the `restricted-files` skill (`.claude/skills/restricted-files/SKILL.md`). **Agents enforce it themselves; the factory does not filter files.**

- `.claude/hooks/restricted_files.py` is a pre-tool-use hook that blocks reads, searches, edits and shell commands that touch restricted files. It prints paths only and fails closed. `.claude/settings.json` wires it up for Claude Code, and `.clinerules/hooks/PreToolUse` does the same for Cline.
- `AGENTS.md` and `CLAUDE.md` state the rule for Codex and other agents. `factory config validate` warns about harnesses that cannot run the hooks.
- `RESTRICTED_MARKERS="a,b"` adds more markers. It can never remove the built-in one.
- In a factory run, the kit is installed before the baseline commit, so it never shows up in a diff. **If the agent changes or removes a kit file, the run is blocked and nothing is pushed.**
- The kit's source is `factory/agent_kit/`. The copies at the repo root must stay identical to it (a unit test checks this).

The kit also ships the shared `pr` skill, so PRs written by hand and factory MRs use the same headings.

---

## 12. Multi-repo tickets

One ticket can change several repos, for example an input interface change in one repo that needs matching updates in its output-quality repo and in shared config. Write **one** ticket; don't split the work.

**1. Make sure the agent's scope covers every repo involved.** A pattern such as `data/*`, or an empty list for any repo, is the simplest way (see "Repo scope and repo inference" in section 4). Size limits count all repos together, so raise them for this agent if you need to:

```toml
# config/agents/ingest-bot.toml
name = "ingest-bot"
enabled = true
service_account = "svc-factory-ingest"
team = "data"
repos = ["data/*", "qa/*", "platform/shared-config"]

[filter]
labels_any = ["ai-ready-ingest"]
projects = ["DATA"]

[overrides.labels]
ready = "ai-ready-ingest"

[overrides.limits]
max_files_changed = 30
max_diff_lines = 1200
```

**2. Name the repos, in the `repo` field or just in the text.** The surest way is the `repo` field, separated by commas, spaces or new lines; the first one is the primary. If the field is empty, the worker infers the repos from the ticket (section 4): naming them in the description ("update data/ingest, then the checks in qa/output-quality") is enough, and otherwise the model picks from the agent's scope. Either way, make the acceptance criteria say what each repo needs:

```
repo:                data/ingest, qa/output-quality, platform/shared-config
acceptance_criteria: - ingest accepts the new `source_v2` input schema
                     - output-quality checks cover source_v2 records
                     - shared-config gets the new key through existing config only
verify_steps:        make test in data/ingest; run the source_v2 suite in qa/output-quality
```

**3. Add the ready label** and set the ready status. A looping worker picks the ticket up on its next cycle, or you can run it now:

```bash
factory run --agent ingest-bot
```

What happens:

- Every repo is cloned into its own directory (`ingest/`, `output-quality/`, `shared-config/`). The agent works from the parent directory, and its instructions list each repo's directory and commands.
- A change across repos is likely to be triaged as hard. A spec is then posted for approval (`ai-spec-approved`) before any code is written. This is a good point to check the plan.
- Gates and each repo's own commands run for every repo that changed. To have the factory run a repo's suite itself, add `[repos."qa/output-quality".commands]`.
- Every changed repo gets the same branch name (`ai/ingest-bot/DATA-123`) and its own MR, and each MR names the others. Untouched repos get nothing. The ticket comment links every MR, and comments and `/apply` work on each MR separately.

**Repo sets.** If a kind of ticket always touches the same repos, list them once instead of in every ticket:

```toml
[intake.repo_sets]
issue_types = {Bug = ["data/ingest", "qa/output-quality", "platform/shared-config"]}
components = {payments = ["web/app", "services/payments"]}
```

Intake adds every matching set to a new ticket's `repo` field, after any repos the source named, and a worker uses the sets for a ticket whose `repo` field is empty. Keys match without regard to case. The agent changes only the repos the ticket needs, so untouched repos in a set get nothing.

**Repos found partway through.** If the agent finds it needs a repo that isn't in its workspace, it reports `{"status": "needs_repos", "repos": ["group/name"]}`. The factory clones the repos into the same sandbox (they must be in the agent's scope), keeps the agent's changes so far, updates the ticket's `repo` field with a comment, and runs the agent again. Asking doesn't use up an attempt; `limits.max_repo_rounds` (2) bounds how often it may ask, and a fix on an existing MR can't add repos.

Current gaps (see [TODO.md](TODO.md)): the MRs aren't linked on GitLab and don't merge together, so you merge them in order yourself (usually shared config first).

Watch the flow in the simulator with `tests/scenarios/cases/multi_repo.toml`:

```bash
factory scenario run tests/scenarios/cases/multi_repo.toml
```

To do the same change by hand instead, add the three repos to a local workspace (section 2), optionally pull in the ticket with `factory workspace ticket DATA-123`, and start your agent at the workspace root, so the kit applies to all three repos.

---

## 13. Working on the factory itself

```bash
python3 -m pytest -q
```

```bash
ruff check factory tests
```

- `.gitlab-ci.yml` runs both on every merge request and on the default branch (Python 3.11 to 3.13). No secrets are needed.
- Tests run against simulators. A network guard blocks every non-local socket.
- Core code depends only on `factory/ports` (Python `Protocol`s). Adapters live in `factory/adapters`, and ruff bans imports of adapters from core.
- To add an adapter, add a module and an alias line in `[plugins.aliases]` (or use a dotted `package.module:Class` path). Each port has a fake and a shared contract suite in `tests/contracts/`.

```
factory/
  ports/       interfaces and value types
  core/        pipeline, claim, readiness, gates, gateway, harnesses, intake, collaboration, feedback
  config/      schema, layered loader, validation, plugin registry
  features/    feature table and resolver
  adapters/    fake/, jira/, gitlab/, mail/, models/, trace/, sandbox/
  agent_kit/   source of the agent kit
  skills/      base skills and the readiness checklist
  cli/         the `factory` command
config/        base.toml, profiles/, agents/
tests/         scenarios/, contracts/, unit/, design/
design/        diagrams, GO_LIVE.md, AGENT_KIT.md
```

---

## Command cheat sheet

| Command | Purpose |
|---|---|
| `factory config validate [--profile P]` | Validate config; for prod, list the missing keys |
| `factory config show [--agent A]` | Print the resolved config, secrets masked |
| `factory features [--agent A]` | Feature states, sources and dependencies |
| `factory agents` | Agents, filters and overlaps |
| `factory run --agent A \| --all-agents [--loop]` | Run workers |
| `factory intake [--loop]` | Poll intake sources |
| `factory scenario run FILE...` | Run simulation scenarios |
| `factory metrics [--days N] [--format prometheus]` | Pipeline metrics |
| `factory grade [--calibrate LABELS.jsonl]` | Grade traces or calibrate the grader |
| `factory improve` | Propose factory improvements as an MR |
| `factory workspace init\|add\|sync\|list\|ticket` | Local workspace management |
