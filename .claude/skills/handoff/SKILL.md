---
name: handoff
description: Compact the current conversation into a handoff document for another agent to pick up.
argument-hint: "What will the next session be used for?"
disable-model-invocation: true
metadata:
  credits:
    author: Matt Pocock
    source: github.com/mattpocock/skills
    commit: 3e16bfa
    license: MIT, see licenses/LICENSE-mattpocock-skills
---

Write a handoff document summarising the current conversation so a fresh agent can continue the work. Save it to `tickets/<KEY>/HANDOFF.md` when the work is a ticket or a `wayfinder` map, and otherwise to `tickets/handoffs/<YYYY-MM-DD>-<slug>.md` (`tickets/` is gitignored, and unlike `/tmp` it survives a reboot). Never save it into a repo.

For a ticket worked with `factory-step`, `STATE.md`, `handoff.json` and the stage files already carry the state (update `handoff.json` first): write only what they lack (an open question, a half-tested theory, a decision taken in chat), and point to them for the rest.

Start the document with the date and time you wrote it, and tell the next agent that every claim was true then but may have moved on: check any state (branches, PRs, issues) before acting on it.

Include a "suggested skills" section in the document, naming which skills the next agent should call the Skill tool for.

Do not duplicate content already captured in other artifacts (specs, plans, ADRs, issues, commits, diffs). Reference them by path or URL instead.

Redact any sensitive information, such as API keys, passwords, or personally identifiable information.

If the user passed arguments, treat them as a description of what the next session will focus on and tailor the doc accordingly.
