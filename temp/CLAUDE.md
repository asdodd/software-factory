# Software factory design

This folder holds the design notes for an agentic software factory that runs offline on a classified, air-gapped network. There is no code here yet.

Start by reading `docs/design-suggestions.md`. It is the current source of truth for the design: supervisor lifecycle, kill switch, sandbox roadmap, knowledge records, what to track, human gate, deferred items, open questions, and sources.

## Working rules

- Treat decisions listed under "Decided" in the design doc as settled. Raise a conflict with the user before working around one.
- Items under "Still open" are for discussion. Offer a recommendation and wait for the user to decide.
- Items under "Deferred items" are parked on purpose. Do not build them unless asked.
- Keep the design doc current. When the user decides something, edit the doc in place and state each fact once.
- Do not add code comments that restate behavior or explain a deletion. History belongs in commit messages.
- Do not write how-tos, walkthroughs or summaries of the design into this folder. Put a fact in the strongest home that fits: a test, an ADR, the glossary, or the customer decision log.
- Cite sources for anything looked up, and say when a source was read only as a search excerpt.

## Context

- Environment: classified, offline, with a government-cloud model endpoint. Everything is built against simulators first, not real tickets.
- Build decisions: Python, pluggable architecture, external connections driven by config files, features toggled by config or CLI argument.
- Agent status uses the GitLab scoped labels ai-task::passed, ai-task::failed and ai-task::needs-attention. A human approves every merge.
