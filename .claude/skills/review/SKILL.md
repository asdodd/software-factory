---
name: review
description: Independent review of a change against its ticket, acceptance criteria and the repo's standards. Use after gates pass and before publishing, ideally on a different model from the one that wrote the code.
---

# Review

You are reviewing a change you did not write. Use the `reviewer` agent so the
review runs on a different model from the implementer; correlated models miss
the same things.

Give the reviewer: the ticket and acceptance criteria, the spec if any, the
diff, and the repo's standards (its `AGENTS.md`, `CLAUDE.md`,
`CONTRIBUTING.md`, style guides).

## What to check

- Each acceptance criterion is met, and a test proves it.
- The change does what the ticket asks and nothing else.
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
