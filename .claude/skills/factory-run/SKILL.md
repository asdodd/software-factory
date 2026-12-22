---
name: factory-run
description: Take one ready ticket end to end - readiness, triage, plan, design, build, test, review, and a merge request for humans. Use when asked to work a ticket, "run the factory" on a ticket, or turn a ticket into an MR.
argument-hint: <TICKET-KEY or ticket text>
---

# Factory run

Take one ticket through the flow in `docs/workflow.md`. Stop at every human
checkpoint. Never merge.

To run one stage at a time instead, use `factory-step`. Both keep
`tickets/<KEY>/STATE.md` and the stage files (`SPEC.md`, `DESIGN.md`,
`TEST.md`, `REVIEW.md`, `MR.md`) in the format it describes, so a run can stop at any
checkpoint and continue with `/factory-step next <KEY>`.

## Steps

Do every step yourself, in this session: no subagents (see `AGENTS.md`).
Each step has a model tier (`docs/models.md`). Run steps back to back while
the tier stays the same. When it changes, stop, update `STATE.md`, and print
the command for the next session. The run then continues with
`/factory-step next <KEY>`.

1. **Load the ticket.** If `tickets/<KEY>/TICKET.md` exists, read it. Otherwise
   fetch it with whatever ticket tool is available (`jira`, `glab`, `gh`, an MCP
   server), or use the text the person pasted. Write it to
   `tickets/<KEY>/TICKET.md` (summary, description, acceptance criteria,
   verify steps, repo field, comments) so later steps share one copy. Run the
   proprietary scan on it and its attachments (`workspace ticket`). Check
   and claim the ticket as `workspace ticket` describes. If someone else
   holds it, stop. At every stop, update the ticket's state comment
   (`factory-step`, "Shared state").
2. **Readiness.** Apply the `readiness` skill. If it fails, draft the comment
   to the reporter, show it, and stop.
3. **Repos and triage.** Apply the `triage` skill. It gives
   `difficulty`, `reason` and `repos`. Make sure each repo is cloned (the
   `workspace` skill), and read each one's `repo_profiles/<name>/PROFILE.md` if it
   exists. Several repos: also follow the `multi-repo` skill.
4. **Plan.** Write the plan with the `spec` skill to `tickets/<KEY>/SPEC.md`
   (a few lines for an easy ticket). If it is more than one MR's worth, plan
   a stack (`stacked-mrs`).
5. **Design.** Sketch the interface changes as sample code with the `design`
   skill, to `tickets/<KEY>/DESIGN.md`. If the ticket is hard or the design
   changes a public interface, show the plan and design and stop until a human
   approves them.
6. **Build.** Create branch `ai/<KEY>` in each repo (one branch per part for
   a stack, built in order: `stacked-mrs`). Build the ticket with the
   `implement` skill, test-first with `tdd`, following the plan and design.
7. **Test.** Run the full tests and lint (the profile's commands; slow ones in
   the background), the ticket's verify steps, and the `gates` skill in every
   changed repo. Write `TEST.md` with before and after evidence. On a failure,
   fix and test again; after two failed attempts, stop and report the ticket
   as failed.
8. **Review.** Stop here and print the command that starts the review on a
   different model (`docs/models.md`). The person runs it, and the
   run continues with `/factory-step next <KEY>`. Review in this session only
   if the person says so, or if the review session isn't set up yet (then
   use a fresh session if you can). Blocking findings go back to step 6
   (they count as an attempt).
9. **Publish (with approval).** Write each MR description with the `pr` skill.
   Show the branch names, MR titles and descriptions, and the ticket comment
   that links them. Push and open the MRs only after the person says go.
10. **Report.** One line per repo: outcome, branch, MR link. Then list anything
   a human must do (approve spec, merge order, answer questions).
11. **Retro.** Run `retro ticket <KEY>` whatever the outcome, including after
   stopping early at a checkpoint or a failure. It proposes a kit MR only if
   the run showed something worth fixing.

## Outcomes

`mr_opened`, `needs_info` (readiness failed or questions asked), `spec_review`,
`blocked` (a gate the agent cannot fix, a repo it cannot reach), `failed`
(attempts exhausted). `mr_opened` carries `ai-task::passed`, or
`ai-task::needs-attention` when the MR lists gaps; `failed` and `blocked`
carry `ai-task::failed`; the rest carry `ai-task::needs-attention` (see
`docs/workflow.md`). Set the label only with the person's go-ahead.

## Afterwards

When people comment on the ticket or the MRs, use the `respond` skill. After
a human merges, continue with `/factory-step deploy <KEY>`, then `monitor`
and `maintain`: they wait on the merge, so they are never part of a one-shot
run.
