---
name: factory-step
description: Work a ticket one stage at a time instead of in one shot - plan, design, build, test, review, publish, deploy, monitor, maintain (plus pull, ready, triage, approve and respond) - with the state kept in tickets/<KEY>/ so each stage can run in its own session. Use when asked to plan, design, build, test, review, publish, deploy, monitor or maintain a ticket on its own, to continue a ticket, or to see where a ticket stands.
argument-hint: <stage> <KEY> | status <KEY> | next <KEY>
---

# Factory step

`factory-run` is the normal way: one session from ticket to open MR.
`factory-step` runs one stage and stops. Use it to redo a stage, to pick up a
ticket at a certain point, or for what comes after the merge (deploy, monitor,
maintain). Both write the same files, so you can switch between them.

## The lifecycle

```
pull -> ready -> triage -> PLAN -> DESIGN -> approve -> BUILD -> TEST -> publish
  -> review -> respond ... human merges ... -> DEPLOY -> MONITOR -> MAINTAIN
```

The capitalized stages are the core: plan, design, build, test, deploy,
monitor, maintain. The rest are checkpoints around them.

## How a step runs

1. Read `tickets/<KEY>/STATE.md` (and `TICKET.md`). Everything a stage needs is
   in `tickets/<KEY>/`, the repos and their profiles (`repo-profile`),
   so a stage never depends on an earlier session's memory. If `STATE.md` has
   a `Resume:` line (left by a rate-limit handover), start there, then delete
   the line.
2. Check the stage's "needs". If it is not met, stop and name the stage to run
   first. If the person asks to skip a stage, say what is skipped and record it
   in the log. Never skip `test`, and never deploy without the person's
   go-ahead.
3. Check the stage's model tier in `docs/models.md` (the difficulty is in
   `STATE.md`), and whether this session's model is cooling after a rate
   limit (the `rate-limit` skill). Watch for limits while the stage runs. If
   this session's model doesn't fit the tier, stop: print the
   `jam` command that runs this stage on the right tier. Otherwise,
   run the stage with the skill it names, write its output file, and update
   `STATE.md`.
4. If the next stage uses the same tier and the person asked for more than
   one stage, carry on. Otherwise stop. Print one line on the result and the
   next command; when the tier changes, use the `jam` form for that tier's
   model and agent (`docs/models.md`), for example
   `next: test on light (codex:<id>): jam codex <flags> "$factory-step test PROJ-123"`.

Run more than one stage only when the person asks (for example "plan and
design PROJ-123"); then stop at the last one they named or at the first human
checkpoint, whichever comes first.

## Stages

| Stage | Needs | Does | Writes | Next |
|---|---|---|---|---|
| `pull` | - | `workspace ticket`: fetch, then check and claim (stops if someone else holds it) | `TICKET.md`; claim in `STATE.md`; `handoff.json` | `ready` |
| `ready` | `TICKET.md` | `readiness` skill; on a fail, drafts the comment to the reporter | acceptance list in `handoff.json`; `QUESTIONS.md` on a fail | `triage`, or wait for answers |
| `triage` | ready passed | `triage` skill; clone the repos (`workspace`), read their profiles; several repos: `multi-repo` | difficulty and repos in `STATE.md` | `plan` |
| **`plan`** | triage done | `spec` skill: approach, changes by repo, tests, risks (a few lines for an easy ticket) | `SPEC.md` | `design` |
| **`design`** | `SPEC.md` | `design` skill: sample interface changes in code, no bodies | `DESIGN.md` | `approve` if hard or a public interface changes; else `build` |
| `approve` | `SPEC.md`, `DESIGN.md` | records that a human approved plan and design, with their corrections applied first | approval in `STATE.md` | `build` |
| **`build`** | design done; approved where needed | branch `ai/<KEY>` in each repo (a stack: `ai/<KEY>-<n>` per part, in order, per `stacked-mrs`) (first check `git ls-remote` that no one else has pushed it); `implement` skill, test-first with `tdd`; follows the approved design | commits | `test` |
| **`test`** | commits on `ai/<KEY>` | the full test suite and lint (profile commands, slow ones in the background), the ticket's verify steps, `factory.acceptance`, then the `gates` skill; records before and after evidence for the MR | `TEST.md` | pass: `publish`; fail: `build` |
| `publish` | test passed on the current commits | `pr` skill (a stack: one MR per part, per `stacked-mrs`); `gates`; push, open the MRs (none in a repo listed in `[code] branch_only`) and link MRs and branches in the state comment ("Shared state") | `MR.md` | `review` |
| `review` | MRs open, or branches pushed | `review` skill, in a separate session on a different model (`docs/models.md`); writes the findings, which the factory posts on the MRs | `REVIEW.md` | `respond` |
| `respond` | MRs open, or branches pushed | `respond` skill on review findings, new comments, failed pipelines, conflicts and ticket edits; fixes go back through `test` | replies in the log | `respond` again; `deploy` once a human merges |
| **`deploy`** | every MR merged by a human | `deploy` skill: the repo's way of shipping, each step with the go-ahead | `DEPLOY.md` | `monitor` |
| **`monitor`** | `DEPLOY.md` | `monitor` skill: profile signals and acceptance criteria where it runs | `MONITOR.md` | healthy: `maintain`; otherwise recommend rollback, draft a fix ticket |
| **`maintain`** | monitor healthy | `maintain` skill: follow-up tickets, profile fixes | `MAINTAIN.md` | `retro` |
| `retro` | the ticket stopped: done, failed, blocked, or waiting on people | `retro ticket <KEY>`: what the kit got wrong or lacked, and what would have been faster; a lesson for the daily run, and a kit MR only for something serious | `RETRO.md` | done, or the stage it was waiting on |

A failed `test` sends the ticket back to `build` and counts as an attempt.
Go on until every acceptance criterion passes, as `factory-run` does. Outcomes and labels are the same as in `factory-run`
(see `docs/workflow.md`).

Run `retro` before ending any session that leaves the ticket at a stop
(`failed`, `blocked`, waiting on people, or done after `maintain`), even if
it was not the stage asked for. It is quick when there is nothing to note.

`approve` is the only stage a person drives: run it when they say the plan
and design are approved (or paste their corrections, which you apply to
`SPEC.md` and `DESIGN.md` first).

## Shared state

`tickets/<KEY>/` lives in one clone. So other people (and your own next
clone) can see where the ticket stands, keep one agent comment on the
ticket with its state, and update it in place at every stop:

```markdown
[factory] state: <stage> <pass | fail | waiting>, next: <stage>
Waiting on: <...>
Owner: <person>   Difficulty: <easy | medium | hard>   Attempts: <n>
Branches: ai/<KEY> in <repo>, <repo>   MRs: <links>
Build model: <agent:model>   Updated: <YYYY-MM-DD>
```

Edit the existing comment rather than adding a new one. If you write its text to a
file first, call it `COMMENT.md`: on a Mac `state.md` is `STATE.md`, and overwrites it. If `tickets/<KEY>/` is
missing for a ticket your person's agent claimed, rebuild it before running a stage. Take `STATE.md` from this comment, the
plan and design from the approval comment, and the code from the branch and
MR. Say what you couldn't recover.

## status `<KEY>` and next `<KEY>`

`status` prints `STATE.md` in a few lines: last stage, what it is waiting on,
attempts, branch and MR links, deploy and monitor results. `next` runs the
stage `STATE.md` names as next, or says what a human must do first.

## STATE.md

Create it on the first stage; keep it short.

```markdown
# <KEY> state

Stage: <last stage run> (<pass | fail | waiting>)
Next: <stage>
Waiting on: <nothing | reporter answers | plan and design approval | MR review | go-ahead to deploy>
Difficulty: <easy | medium | hard>
Repos: <name>, <name>
Branch: ai/<KEY>   (a stack: one line per part, ai/<KEY>-<n> <MR> <status>)
Build model: <model id that ran build>
Owner: <person the ticket is assigned to>
Attempts: <n>   (each one in handoff.json)
Updated: <YYYY-MM-DD>

## Log

- <YYYY-MM-DD> <stage> (<model>): <one-line result>
```

Commits are the source of truth for code: if the repos have moved on since
`TEST.md` or `REVIEW.md` was written (new commits on `ai/<KEY>`), those results
are stale and the stage runs again.

## handoff.json

A new session remembers nothing, so what a successor needs to resume sits
in `tickets/<KEY>/handoff.json`, in fields a program can read. `STATE.md`
says which stage the ticket is at; `handoff.json` holds the rest. Create it
at `pull`, and update it in the same step as the work it records.

```json
{
  "ticket": "PROJ-123",
  "goal": "<what the ticket is for, in one sentence>",
  "now": "<where the work stands, in one sentence>",
  "next_step": "<the next concrete action, not just the stage>",
  "acceptance": [
    {"criterion": "<from the ticket>", "check": "<command that proves it, or null>", "status": "fail", "evidence": null}
  ],
  "evidence": [
    {"command": "<command run>", "result": "pass", "summary": "<one line>"}
  ],
  "failed_approaches": [
    {"tried": "<approach>", "why_rejected": "<what showed it was wrong>"}
  ],
  "effects": [
    {"at": "<ISO time>", "kind": "comment | label | push | mr", "target": "<ticket, branch or MR>", "ref": "<URL or sha>"}
  ],
  "attempts": [
    {"n": 1, "agent": "claude", "model": "<id>", "branch": "ai/PROJ-123", "kit": "<kit commit sha>", "started": "<ISO time>", "outcome": "<pass | fail | stopped>"}
  ],
  "overrides": [
    {"at": "<ISO time>", "who": "<person>", "what": "<approved, injected a prompt, killed, reopened>"}
  ],
  "cost": [
    {"stage": "build", "requests": 0, "tokens": null, "minutes": 0}
  ]
}
```

- **Acceptance starts all failing.** `ready` copies each criterion from the
  ticket with status `fail`, and a `check` command where one can prove it.
  `python3 -B -m factory.acceptance <KEY> --dir repos/<name>` runs the checks
  and fills in status and evidence: with `--before` before building, without
  it in `test`. A criterion with no `check` flips to `pass` only in `test`,
  with evidence that shows it. `person` is for one that only a person can judge,
  with the reason as its evidence.
- **Log every external write** in `effects` as soon as it is made. Before
  making one, check `effects`, so a resumed session never posts, labels or
  pushes twice. Its `at` is the output of `date -u +%FT%TZ`, never a time typed
  from memory.
- **Record dead ends** in `failed_approaches` when you drop an approach, so
  the next session doesn't try it again.
- **One entry per attempt** in `attempts`; a failed `test` ends one.
- **Overrides** record what a human decided or did outside the agent: an
  approval, a prompt they injected, a kill, a reopen. They tell reviewers a
  human decision from an agent one.
- **Cost:** fill in what the session can see; leave a field `null` rather
  than guess.
