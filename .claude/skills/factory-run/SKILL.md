---
name: factory-run
description: Take one ready ticket end to end — readiness, triage, spec, implement, gates, review, and a merge request for humans. Use when asked to work a ticket, "run the factory" on a ticket, or turn a ticket into an MR.
argument-hint: <TICKET-KEY or ticket text>
---

# Factory run

Take one ticket through the flow in `docs/workflow.md`. Stop at every human
checkpoint. Never merge.

## Steps

1. **Load the ticket.** If `tickets/<KEY>/TICKET.md` exists, read it. Otherwise
   fetch it with whatever ticket tool is available (`jira`, `glab`, `gh`, an MCP
   server), or use the text the person pasted. Write it to
   `tickets/<KEY>/TICKET.md` (summary, description, acceptance criteria,
   verify steps, repo field, comments) so later steps share one copy.
2. **Readiness.** Apply the `readiness` skill. If it fails, draft the comment
   to the reporter, show it, and stop.
3. **Repos and triage.** Run the `triager` agent with the ticket. It returns
   `difficulty`, `reason` and `repos`. Make sure each repo is cloned (the
   `workspace` skill). Several repos: also follow the `multi-repo` skill.
4. **Spec (hard only).** Run the `spec-writer` agent. Save the spec to
   `tickets/<KEY>/SPEC.md`, show it, and stop until a human approves it.
5. **Implement.** Create branch `ai/<KEY>` in each repo. Run the `implementer`
   agent with the ticket, the spec if any, and the repo directories.
6. **Gates.** Apply the `gates` skill to the diff in every changed repo. On a
   failure, send the failures back to the `implementer` and try again; after
   two failed attempts, stop and report the ticket as failed.
7. **Review.** Run the `reviewer` agent on the diff. Blocking findings go back
   to step 5 (they count as an attempt).
8. **Publish (with approval).** Write each MR description with the `pr` skill.
   Show the branch names, MR titles and descriptions, and the ticket comment
   that links them. Push and open the MRs only after the person says go.
9. **Report.** One line per repo: outcome, branch, MR link. Then list anything
   a human must do (approve spec, merge order, answer questions).

## Outcomes

`mr_opened`, `needs_info` (readiness failed or questions asked), `spec_review`,
`blocked` (a gate the agent cannot fix, a repo it cannot reach), `failed`
(attempts exhausted). Name the label the ticket should carry for each (see
`docs/workflow.md`), and set it only with the person's go-ahead.

## Afterwards

When people comment on the ticket or the MRs, use the `respond` skill.
