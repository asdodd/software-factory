# Models: which model runs which stage

One session takes a ticket from start to open MR. By hand it stays on one model:
switching partway means a new session that has to reload the ticket, and we pay
per request. A supervised run can change models between steps, because the runner
resumes the same session on the next one. Review is the exception: it always runs on a different model from
the one that built the change, so the reviewer doesn't share the writer's blind
spots.

The agent never switches its own model and never starts another agent.
In a supervised run the runner starts each role on its model
(`[agent.models]` in `factory.toml`): `work` builds the change and answers what
comes back, always in the session it built it in, and `review` reviews it. Any
model ID works for either. By hand, the session
prints the command that starts the review, and you run it.

## How the factory picks a model (supervised runs)

A ticket has four steps: triage, plan, build and review. All of this is on the board's Settings page, under Models, and in
`factory/choosing.py`.

- **Defaults.** You give a model and an effort for each step in `[agent.models]` and `[agent.efforts]` (`triage`,
  `plan`, `work`, `review`). Triage and plan go by the build's when left out. Unless a switch below is on, every ticket
  runs on these.
- **Ranking.** `ranking` in `[agent.choose]` lists the models the factory may move to, the best first. Import Models asks
  Claude Code, Codex or the Claude API which models you have, and the efforts of each. The supervisor asks once a day. A model that its tool stopped listing leaves the
  ranking, and the board says so once.
- **Pick by Difficulty** (`by_difficulty`, off). Triage says easy, medium or hard. An easy ticket is planned and built on
  the model one place lower in the ranking, a hard one on the model one place higher, and a medium one on the defaults.
  Where there is no such model, the effort moves one level instead.
- **Save Limits** (`by_limits`, off). At `below_percent` (20) or less of a weekly subscription limit, each step goes one
  place lower. When one model has that little of its requests or tokens left, the nearest better model that isn't low
  takes over, else a cheaper one. Only what the provider or Claude Code reports counts: nothing is guessed.
- **Lowest.** No switch goes below `lowest_model` or `lowest_effort`. Your own defaults may.

Steps that share a model and effort share a run. Otherwise each gets its own, and one more start. Each MR's
description lists the model of each step under "Models by Step", and so do the ticket's card, its full context, the
comment on a finished ticket, and Completed Tickets.

## Setup (fill in on the machine that runs the factory)

The `<...>` values below are placeholders. Run the `models` skill
(`/models`) the first time the kit runs on the remote machine. It finds the
available models, fills in this section, and proposes the change as an MR.
Run it again when a `jam` launch fails because a model is missing,
or about once a month.

- **Launch commands,** one per agent. The first prompt calls the skill the
  agent's way: `/factory-step ...` in Claude Code, `$factory-step ...` in
  Codex.
  - Claude Code: `jam claude <flags that pick the model> "/factory-step <stage> <KEY>"`
  - Codex: `jam codex <flags that pick the model> "$factory-step <stage> <KEY>"`
  - <how `jam` chooses a model for each agent: fill in>
- **List available models:** `<command>`

### Tiers

Each tier lists models in priority order. Use the first one that is
available, and record which one ran in `STATE.md`. Write each model as
`<agent>:<model id>` (for example `claude:<id>` or `codex:<id>`), so the
handover knows which `jam` command to print. A tier can mix agents.

| Tier | For | Models, in priority order |
|---|---|---|
| `light` | Mechanical stages: fetch, check, run, summarize, fill in a template | `<model>`, `<model>` |
| `standard` | Judgement on a clear path: easy builds and plans, monitoring | `<model>`, `<model>` |
| `strong` | Open design, hard builds, hard bugs, research | `<model>`, `<model>` |
| `review` | Reviewing a build | The model a person names as `review` in `[agent.models]`, whichever it is: a small, cheap one is fine. With none named, not the model that built the change, and preferably the other agent: if Claude built it, Codex reviews, and the other way round. |

**Choosing models** (the `models` skill does this): list what's available. For each tier, order the
candidates by capability against cost, so that `light` holds the cheapest
model that can follow a skill reliably and `strong` holds the most capable.
Record the choice here with the date (`<YYYY-MM-DD>`). If no model is left
for `review` after the removals, review on the build model in a fresh
session, and say so in `REVIEW.md`.

**Not set up yet:** every stage runs on whatever model the session has, and
review uses a fresh session (`/clear` in Claude Code, `/new` in Codex, then
the review stage).

## Which tier

A `factory-run` uses the tier of the ticket's build: `strong` in a supervised
run, because the difficulty isn't known when it starts. By hand, `standard` is
enough for a ticket you know is easy. The table is for stages run on their own
with `factory-step`.

| Stage | Easy ticket | Hard ticket |
|---|---|---|
| `pull`, `ready`, `triage`, `status`, `next` | `light` | `light` |
| `plan` (`spec`) | `standard` | `strong` |
| `design` | `standard` | `strong` |
| `approve` (apply corrections) | `light` | `standard` |
| `build` | `standard` | `strong` |
| `test` (run tests, verify steps, `gates`) | `light` | `light` |
| `review` | `review` | `review` |
| `publish` (`pr` text, ticket comment) | `light` | `light` |
| `respond`: questions and acknowledgements | `light` | `light` |
| `respond`: change requests, failed pipelines, conflicts | the ticket's `build` tier | the ticket's `build` tier |
| `deploy` | `standard` | `standard` |
| `monitor` | `standard` | `standard` |
| `maintain`, `retro ticket` | `light` | `light` |

Side skills: `intake` and `readiness` are `light`. `diagnosing-bugs`,
`research`, `improve-codebase-architecture` and charting with `wayfinder`
are `strong`. A wayfinder research ticket is `standard`. Batch `retro` is
`standard`.

A repo's profile can raise a stage's tier for that repo (in "Skill notes"),
for example "`test`: standard, because the gates here need judgement". It
can't lower a tier, and it can't change the `review` rule.

## Handing over

Hand over for the review, for a rate limit, or to escalate, and for nothing
else. Stop after writing `STATE.md`, and print:

```
next: <stage> on <tier> (<model>)
jam <claude|codex> <flags for that model> "<skill call for that agent>"
```

For several tickets at once, run `pull`, `ready` and `triage` for all of them
in one `light` session.

## Rate limits

- **Limit:** each model's bucket holds about 300 requests and refills at one
  per 40 seconds. A burst past it slows every request to about 40 seconds.
  These numbers are for Claude. <Confirm on the remote machine whether the
  bucket is per model or shared, and fill in Codex's limits and error
  messages, which differ.>
- **Seeing what's left:** the board's Model Usage page lists every model the provider
  reports, with their limits. `by` in `[limits]` says what limits us, and only that
  is shown: `requests`, `tokens` or `subscription`. Left at `auto`, it is tokens
  if the provider reports any limit on them, and requests otherwise.
  `factory/limits.py` describes the settings, and `[limits.models]` picks and names the models whose
  bars are on the dashboard, by the same IDs as `[agent.models]`.
  `python3 -B -m factory.limits` prints the same list.
  - Claude subscription: `by = "subscription"`. The board says that balances
    aren't supported, unless Claude Code reports them: with
    `factory/subscription.py` as the kit's status line, it shows the 5-hour and
    weekly percentages exactly as last reported, with their age. Nothing is
    counted or estimated.
  - Paid per request: `command`. <Fill in the provider's command.>
  - Claude API, limited by tokens too: leave `command` empty and set
    `ANTHROPIC_ADMIN_KEY` to an Admin API key. It gives each limit, but not
    what is left, so there are no bars. Only the supervisor needs the key: keep
    it in a file that only `factory-supervisor.service` loads, because agents
    load the usual `env`.
- **Detecting it and handing over:** the `rate-limit` skill. It logs events
  in `state/rate-limits.tsv` (a local file, gitignored) and picks the next
  model from the tables above.
- **Switching rule:** go to another model in the same tier, or a higher one,
  never a lower one. If the whole `light` tier is limited, ask before
  using a higher tier. If nothing fits, wait.
- **Why each tier lists more than one model:** a tier with a single model
  can't hand over. The `models` skill keeps at least two in each tier where
  that's possible.

## Escalating

- A stage that is unsure, keeps failing, or meets something the skill
  doesn't cover stops, and hands over one tier up. It records why in the
  `STATE.md` log. Don't push on with a model that's struggling.
- `triage` sets a ticket's difficulty, and so its tiers. When `triage` is
  unsure, it says "hard".
- A `test` failure goes back to `build` on the build tier. The `light`
  model reports the failure; it doesn't diagnose it.
- Never move down a tier partway through a stage.

## Learning from runs

`retro ticket` checks the tiers too. A cheap stage that had to be redone or
escalated is a reason to move that stage up. A strong stage that turned out
to be routine (across several tickets) is a reason to move it down. Changes
go to this file, or to a repo's profile, as a `retro` lesson.
