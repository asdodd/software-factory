# Models: which model runs which stage

Strong models are expensive. Many factory stages are mechanical (pulling a
ticket, checking readiness, running tests, writing the MR text), so they run
on a cheaper model. The strong models are kept for planning, design and hard
builds. Review always runs on a different model from the one that built the
change, so the reviewer doesn't share the writer's blind spots.

The agent never switches its own model and never starts another agent.
When the next stage needs a different tier, the session stops and prints
the command that starts the next one. You run it, so there is still only
one agent at a time (see `AGENTS.md`).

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
| `review` | Reviewing a build | Never pick: Sonnet 5.5, Opus 5, and whichever model built the change. Of the rest, the most capable model available (the provider's current flagship, not a small or fast tier). Prefer the other agent: if Claude built it, Codex reviews, and the other way round. |

**Choosing models** (the `models` skill does this): list what's available. For each tier, order the
candidates by capability against cost, so that `light` holds the cheapest
model that can follow a skill reliably and `strong` holds the most capable.
Record the choice here with the date (`<YYYY-MM-DD>`). If no model is left
for `review` after the removals, review on the build model in a fresh
session, and say so in `REVIEW.md`.

**Not set up yet:** every stage runs on whatever model the session has, and
review uses a fresh session (`/clear` in Claude Code, `/new` in Codex, then
the review stage).

## Stage tiers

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

- **Run stages back to back while the tier stays the same.** Every new
  session costs requests to reload the ticket. Group neighbouring stages on
  one tier: `pull`, `ready` and `triage` in one `light` session; `test` and
  `publish` together once review approves.
- **When the tier changes,** stop after writing `STATE.md`, and print:

  ```
  next: <stage> on <tier> (<model>)
  jam <claude|codex> <flags for that model> "<skill call for that agent>"
  ```

  `factory-run` works the same way: it runs until the tier changes, prints
  the command, and continues with `/factory-step next <KEY>`.
- **The same model in a session is fine.** If the session's model already
  fits the next stage's tier (or is better), carry on: don't hand over just
  to save tokens on a short stage. Hand over when the stage is long (a
  build, a full review) or when the rule demands it (review).
- **Light work across tickets.** For several tickets at once, run `pull`,
  `ready` and `triage` for all of them in one `light` session.

## Rate limits

- **Limit:** each model's bucket holds about 300 requests and refills at one
  per 40 seconds. A burst past it slows every request to about 40 seconds.
  These numbers are for Claude. <Confirm on the remote machine whether the
  bucket is per model or shared, and fill in Codex's limits and error
  messages, which differ.>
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
go to this file, or to a repo's profile, through the normal retro MR.
