@AGENTS.md

<!-- agent-kit:restricted-files:begin -->
## Mandatory: restricted files

Never read, open, search, print, summarize, copy, or diff any file whose path or
content contains the word "proprietary" (any letter case). Restricted files are
still on disk: scope searches to avoid them, never work around a blocked tool
call, and if the task needs one, stop and report `blocked`, naming the path
only. The full rule is the `restricted-files` skill in `.claude/skills/`.
<!-- agent-kit:restricted-files:end -->

## Cost: fewer requests, not fewer tokens

Our API provider charges per request (each model call), not per token. Every
round of tool calls is a new request, so do as much as you can in each one:

- Send independent tool calls together in one response (reads, searches,
  edits, and checks that do not depend on each other).
- Chain shell steps into one command (`a && b && c`) or a short script rather
  than running them one at a time.
- Plan before exploring: list what you need, then fetch it all at once.
- Make an edit and the test or lint that checks it in the same turn.
- Spawn subagents only when the task needs them; each one makes its own
  string of requests.

Calls that need an earlier result still wait for it. Never guess at a result
just to save a turn.
