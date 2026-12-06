---
name: maintain
description: Close out a shipped ticket and keep the repo healthy afterwards - follow-ups from review and monitoring, small debt the change exposed, the repo profile, and a short retro note. Use after monitoring says a change is healthy, or when asked to tidy up after a ticket.
---

# Maintain

The ticket is shipped and healthy. This stage leaves things better for the
next ticket, without starting new work under this one.

1. **Follow-ups.** Collect minor review findings (`REVIEW.md`), anything
   `MONITOR.md` flagged, `TODO`s the change added, and debt it exposed. Draft
   each as its own ticket with the `intake` skill; show them, and file them
   only with the person's go-ahead. Never fix them on this ticket's branch.
2. **Repo profile.** If a command, the MR format, the deploy or the monitor
   steps were wrong or missing, propose the fix with `repo-profile update`.
3. **Docs and glossary.** If the change renamed a domain concept or made a
   hard-to-reverse decision, propose a `GLOSSARY.md` or ADR update with the
   `domain-modeling` skill (only where the repo keeps them).
4. **Close out.** Write `tickets/<KEY>/MAINTAIN.md` with the follow-up
   tickets, profile changes and a two-line retro note (what went well, what
   cost time), for the `retro` skill to grade later. Suggest the ticket's
   final label; a human closes it.
