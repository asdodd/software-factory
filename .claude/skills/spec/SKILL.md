---
name: spec
description: Write the plan for a ticket - approach, changes by repo, tests, risks - short enough to approve in five minutes. Hard tickets need a human's approval before any code is written. Use for the plan stage, when triage says hard, or when the person asks for a plan first.
---

# Spec

Read the ticket, the relevant code and the repo's profile first. The spec is
the ticket's plan; it is short - a reviewer should approve or correct it in
five minutes. For an easy ticket, Approach and Tests are enough. The `design`
skill then shows the interface changes as sample code in `DESIGN.md`.

```markdown
# Spec: <KEY> <summary>

## Approach
<three to six sentences: what changes and why this way>

## Changes by repo
- `group/name`: <files or modules, what changes in each>

## Interfaces and data
<any API, schema, config or message change in a line each, "none" if none;
the code sketch goes in DESIGN.md>

## Tests
<what proves each acceptance criterion; the regression test for a bug>

## Risks and rollback
<one-way doors, who is affected, how to roll back>

## Deploy and monitor
<how it ships and what to watch afterwards, if it differs from the profile>

## Merge order
<multi-repo only: which MR merges first>

## Open questions
1. <only questions that change the approach>
```

Save it to `tickets/<KEY>/SPEC.md`. For a hard ticket, or a design that
changes a public interface, the ticket waits with `ai-spec-review` until a
human approves the plan and design (`ai-spec-approved`). Implementation follows the
approved spec; if the code shows the spec was wrong, stop and say so instead
of drifting.
