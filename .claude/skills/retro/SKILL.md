---
name: retro
description: Grade recent factory runs and propose improvements to this kit's skills and repo profiles as an MR. Use after a batch of tickets, or when asked how the factory is doing.
---

# Retro

## Grade

For each run (a ticket's transcript, diff, gate results and outcome), score:

| Measure | Scale |
|---|---|
| `verbosity` | 1 (terse) to 5 (padded) - comments, MR text, replies |
| `wasted_tool_calls` | count of calls that added nothing (repeated reads, failed guesses, serial calls that could have been batched) |
| `excess_tests` | count of tests beyond what the criteria need, or tautological ones |

Add a one-line note per run. Before trusting the grades, compare them with 20
or more runs a human labelled; trust them only at 80% agreement or better
(within one point).

Write the results to `retro/<date>.md`: one row per run, then outcomes
(MRs opened, merged, needs_info, blocked, failed), gate failures by gate, and
the most common review findings.

## Improve

From the grades and outcomes, propose specific edits to `.claude/skills/**`,
`repo_profiles/**` or `AGENTS.md`: each with the problem it fixes and the runs
that show it. A problem in one repo only (a wrong command, a format the team
rejected) belongs in that repo's profile, not in a skill. Open them as an MR on this repo with the `pr` skill. Never apply
them directly; humans merge.
