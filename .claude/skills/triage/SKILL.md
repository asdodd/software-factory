---
name: triage
description: Decide whether a ticket is easy or hard and which repos it touches. Use after readiness passes and before implementing; hard tickets need a spec first.
---

# Triage

## Difficulty

**Easy:** one coherent change, the approach is obvious from the ticket and the
code, no interface or data changes others depend on, low risk to roll back.

**Hard:** any of these - several repos, a public interface or schema change, a
migration or other one-way door, an unclear approach, more than a few modules,
more than one MR's worth of code (a stack, see `stacked-mrs`),
or acceptance criteria that leave real design choices open. Hard tickets get a
spec (the `spec` skill) that a human approves before code is written.

When unsure, say hard.

## Repos

Resolve in this order, stopping at the first that gives an answer:

1. The ticket's repo field (comma, space or newline separated; first is primary).
2. A repo set the team keeps for the ticket's issue type or component, if any.
3. Repos named in the summary, description or human comments, as a path
   (`data/ingest`) or inside a git-host URL, in the order they appear.
4. The only repo in scope, if there is exactly one.
5. A reasoned pick from the repos in scope, with the reason stated.

State how the repos were found ("named in the ticket", "only repo in scope",
"picked: ...") so people can correct it. If nothing fits, the ticket goes back
as "The repo is not identified".

## Output

```json
{"difficulty": "easy|hard", "reason": "<one sentence>", "repos": ["group/name"], "how": "<how they were found>"}
```
