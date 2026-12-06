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
- Verification is real: the tests and verify steps ran, and their output
  shows it. "It compiles" is not verification.

## Two axes, kept apart

Tag every finding with one axis, and judge each axis on its own so one
can't hide the other. A change can follow every standard and build the wrong
thing, or do exactly what the ticket asked and break the repo's conventions.

- **Spec:** acceptance criteria missing or only partly met; behaviour nobody
  asked for (scope creep); criteria that look met but where the code does
  something subtly different.
- **Standards:** the repo's documented rules (cite the file and the rule),
  then these code smells. Each smell is a hint, not a rule: label it
  "possible", and drop it if the repo's standards allow it or a tool already
  checks it.
  - Mysterious name: a name that doesn't say what the thing does or holds.
  - Duplicated code: the same logic in more than one hunk or file.
  - Feature envy: a function that uses another object's data more than its
    own.
  - Data clumps: the same few values always passed together.
  - Primitive obsession: a string or int standing in for a domain type.
  - Speculative generality: parameters, hooks or abstractions the ticket
    doesn't need.
  - Shotgun surgery: one change forces edits scattered across many files.

## Hard or large changes: three lenses

For a hard ticket, or a diff over about 200 lines or 5 files, go through the
diff once more for each lens below. Write down each lens's findings before
starting the next one, and argue each lens properly, even where it disagrees
with the previous one.

- **Skeptic:** which inputs, states or orderings break it? Which error paths
  are unhandled or silently swallowed? What does the author believe that
  isn't proven?
- **Architect:** does the design serve the ticket's goal, or a goal the
  author assumed? Where are the coupling points and boundary leaks? Which
  assumptions about scale, concurrency or ordering break first?
- **Minimalist:** what can be deleted without losing the goal? Which
  abstractions have a single caller? Which flexibility has no second use?

Then judge the lenses. They are adversarial on purpose, so drop false
positives, overreach and style passed off as substance, and say which ones
you dropped and why.

## Output

```json
{"verdict": "approve|changes_needed", "findings": [{"severity": "blocking|minor", "axis": "spec|standards", "file": "path", "line": 0, "issue": "...", "fix": "..."}]}
```

Only blocking findings send the change back. Minor findings go in the MR
description under "How verified" or as follow-ups.
