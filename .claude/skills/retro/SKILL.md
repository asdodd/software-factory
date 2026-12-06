---
name: retro
description: Improve this kit from real runs. `retro ticket <KEY>` runs at the end of every ticket run - asks what the kit got wrong or lacked, and opens an MR on this repo only if there is a concrete fix. `retro` with no argument grades a batch of runs. Use when a ticket run ends (any outcome), after a batch of tickets, or when asked how the factory is doing.
argument-hint: ticket <KEY> | (no argument for a batch)
---

# Retro

## ticket `<KEY>`: at the end of every ticket run

Run this as the last step whenever work on a ticket stops: an MR opened,
questions asked, blocked, failed, or `maintain` done. It is short: most runs
should end with "nothing to change".

1. **Look back.** From this session and `tickets/<KEY>/` (the stage files and
   the `STATE.md` log), note where the kit cost time or got it wrong:
   - a skill step that was wrong, missing, unclear or contradicted another;
   - a repo command, format or convention the profile lacked or had wrong;
   - a gate that missed a problem or blocked a good change;
   - a human correction (plan, design, review, MR comment) the kit could
     have prevented;
   - requests wasted on serial calls, repeated reads or guessing.
2. **Keep only what is worth an MR.** A finding qualifies only if it names
   a specific edit to `.claude/skills/**`, `repo_profiles/**`, `AGENTS.md` or
   `docs/`, and this run shows the problem. Leave out praise, one-off bad
   luck, problems in the target repo's own code (those are follow-up tickets
   through `intake`), and anything an open retro MR on this repo already
   proposes (check with `glab mr list` or `gh pr list`). A problem in one repo
   only belongs in that repo's profile, not in a skill.
3. **Record it.** Append to `tickets/<KEY>/RETRO.md`: the date, the stage
   reached, two lines on what went well and what cost time, and each
   qualifying finding with its proposed edit. If nothing qualifies, write
   "Nothing to change" and stop here: no branch, no MR.
4. **Propose it.** On this repo, branch `ai/retro-<KEY>` from the default
   branch, make the edits, and write the MR with the `pr` skill. Put the
   ticket key and the evidence (what happened, at which stage) under "Why".
   Show the diff and MR text, then push and open it only after the person's
   go-ahead. Never merge, and never apply kit changes outside the MR.
5. **Report** one line: "retro: nothing to change", or the MR link.

## Batch: grade recent runs

For each run (a ticket's transcript, diff, gate results, outcome and
`RETRO.md`), score:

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
the most common review findings and `RETRO.md` findings.

From the grades and outcomes, propose specific edits to `.claude/skills/**`,
`repo_profiles/**` or `AGENTS.md`: each with the problem it fixes and the runs
that show it. Findings that repeat across tickets but were too small to act on
one at a time belong here. Open them as one MR on this repo with the `pr`
skill, the same way as step 4 above. If nothing qualifies, say so and open
nothing.
