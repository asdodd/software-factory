---
name: review
description: Independent review of a change against its ticket, acceptance criteria and the repo's standards. Use after gates pass and before publishing, as a deliberate skeptical second pass in the same session.
---

# Review

Review the change yourself, in this session: no subagents (see `AGENTS.md`). You
probably wrote it, so you share its blind spots: switch stance on purpose.
Re-read the ticket first, then read the diff as if a stranger wrote it, looking
for reasons it is wrong.

Read: the ticket and acceptance criteria, the spec if any, the
diff, and the repo's standards (its `AGENTS.md`, `CLAUDE.md`,
`CONTRIBUTING.md`, style guides), plus the Conventions, Gotchas and `review`
notes in its profile, `repo_profiles/<name>/PROFILE.md`, if it has one.

## What to check

- Each acceptance criterion is met, and a test proves it.
- The change does what the ticket asks and nothing else, and matches the
  approved `DESIGN.md` if there is one.
- Correctness: edge cases, error paths, concurrency, data loss.
- Tests exercise the real code path; no tautologies; no weakened assertions.
- Security: injection, secrets in code or logs, unsafe deserialization,
  permission checks.
- Fits the repo's conventions and existing abstractions.

## Output

```json
{"verdict": "approve|changes_needed", "findings": [{"severity": "blocking|minor", "file": "path", "line": 0, "issue": "...", "fix": "..."}]}
```

Only blocking findings send the change back. Minor findings go in the MR
description under "How verified" or as follow-ups.
