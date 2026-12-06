---
name: factory-step
description: Work a ticket one stage at a time instead of in one shot - pull, ready, triage, plan, approve, implement, gates, review, publish, respond - with the state kept in tickets/<KEY>/ so each stage can run in its own session. Use when asked to plan, implement, review or publish a ticket on its own, to continue a ticket, or to see where a ticket stands.
argument-hint: <stage> <KEY> | status <KEY> | next <KEY>
---

# Factory step

`factory-run` takes a ticket from start to MR in one go. `factory-step` runs
one stage of the same flow and stops, so a person can look at the result,
come back later, or clear the context in between. Both write the same files,
so you can switch between them partway through a ticket.

Do the work yourself, in this session: no subagents (see `AGENTS.md`).

## How a step runs

1. Read `tickets/<KEY>/STATE.md` (and `TICKET.md`). Everything a stage needs is
   in `tickets/<KEY>/`, the repos and their `repo_profiles/<name>/PROFILE.md`,
   so a stage never depends on an earlier session's memory.
2. Check the stage's "needs". If it is not met, stop and name the stage to run
   first. If the person asks to skip a stage, say what is skipped and record it
   in the log; never skip `gates`, and never publish without the go-ahead.
3. Run the stage with the skill it names, write its output file, and update
   `STATE.md`.
4. Stop. Print one line on the result and the next command, for example
   `next: /factory-step gates PROJ-123`.

Run more than one stage only when the person asks (for example "plan and
implement PROJ-123"); then stop at the last one they named or at the first
human checkpoint, whichever comes first.

## Stages

| Stage | Needs | Does | Writes | Next |
|---|---|---|---|---|
| `pull` | - | `workspace ticket` | `TICKET.md` | `ready` |
| `ready` | `TICKET.md` | `readiness` skill; on a fail, drafts the comment to the reporter | `QUESTIONS.md` on a fail | `triage`, or wait for answers |
| `triage` | ready passed | `triage` skill; clone the repos (`workspace`), read their profiles; several repos: `multi-repo` | difficulty and repos in `STATE.md` | hard: `plan`; easy: `implement` (or `plan` if the person wants one) |
| `plan` | triage done | `spec` skill | `SPEC.md` | wait for `approve` |
| `approve` | `SPEC.md` | records that a human approved the spec, with their corrections applied | approval in `STATE.md` | `implement` |
| `implement` | triage done; hard: spec approved | branch `ai/<KEY>` in each repo, `implement` skill (and `tdd`) | commits | `gates` |
| `gates` | commits on `ai/<KEY>` | `gates` skill on every changed repo | `GATES.md` | pass: `review`; fail: `implement` |
| `review` | gates passed on the current commits | `review` skill | `REVIEW.md` | approve: `publish`; blocking: `implement` |
| `publish` | review approved | `pr` skill; show branches, MR text and the ticket comment; push and open only after the go-ahead | `MR.md` (descriptions and links) | `respond` |
| `respond` | MRs open | `respond` skill on new comments | replies in the log | `respond` again, or done |

A failed `gates` or a blocking `review` sends the ticket back to `implement`
and counts as an attempt. After two failed attempts, stop and mark it
`failed`, as `factory-run` does. Outcomes and labels are the same as in
`factory-run`.

`approve` is the only stage a person drives: run it when they say the spec is
approved (or paste their corrections, which you apply to `SPEC.md` first).

## status `<KEY>` and next `<KEY>`

`status` prints `STATE.md` in a few lines: last stage, what it is waiting on,
attempts, branch and MR links. `next` runs the stage `STATE.md` names as next,
or says what a human must do first.

## STATE.md

Create it on the first stage; keep it short.

```markdown
# <KEY> state

Stage: <last stage run> (<pass | fail | waiting>)
Next: <stage>
Waiting on: <nothing | reporter answers | spec approval | go-ahead to publish | MR comments>
Difficulty: <easy | hard>
Repos: <name>, <name>
Branch: ai/<KEY>
Attempts: <n>/2
Updated: <YYYY-MM-DD>

## Log

- <YYYY-MM-DD> <stage>: <one-line result>
```

Commits are the source of truth for code: if the repos have moved on since
`GATES.md` or `REVIEW.md` was written (new commits on `ai/<KEY>`), those
results are stale and the stage runs again.
