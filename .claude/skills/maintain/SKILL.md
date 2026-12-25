---
name: maintain
description: Close out a shipped ticket and keep the repo healthy afterwards - follow-ups from review and monitoring, small debt the change exposed, the repo profile, then a retro on the kit. Use after monitoring says a change is healthy, or when asked to tidy up after a ticket.
---

# Maintain

The ticket is shipped and healthy. This stage leaves things better for the
next ticket, without starting new work under this one.

1. **Follow-ups.** Collect what `MONITOR.md` flagged, `TODO` comments the change
   added, and debt it exposed that no file in `.software-factory/TODO/` holds
   yet. Draft each as its own ticket with the `intake` skill; show them, and file
   them only with the person's go-ahead. Never fix them on this ticket's branch.
   If the change ran into structural friction (a shallow module, logic
   scattered across files, code that is hard to test), suggest that the
   person run `/improve-codebase-architecture` on that area.
2. **Repo profile.** If a command, the MR format, the deploy or the monitor
   steps were wrong or missing, propose the fix with `repo-profile update`.
3. **Docs and glossary.** If the change renamed a domain concept or made a
   hard-to-reverse decision, propose a `GLOSSARY.md` or ADR update with the
   `domain-modeling` skill (only where the repo keeps them).
4. **Close out.** Write `tickets/<KEY>/MAINTAIN.md` with the follow-up
   tickets and profile changes. Suggest the ticket's final label; a human
   closes it.
5. **Retro.** Run `retro ticket <KEY>`: what this ticket showed about the kit
   itself, and an MR on this repo only if there is a concrete fix.
