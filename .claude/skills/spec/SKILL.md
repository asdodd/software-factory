---
name: spec
description: Write a short implementation spec for a hard ticket, for a human to approve before any code is written. Use when triage says hard or the person asks for a plan first.
---

# Spec

Read the ticket and the relevant code first. The spec is short - a reviewer
should approve or correct it in five minutes.

```markdown
# Spec: <KEY> <summary>

## Approach
<three to six sentences: what changes and why this way>

## Changes by repo
- `group/name`: <files or modules, what changes in each>

## Interfaces and data
<any API, schema, config or message change; "none" if none>

## Tests
<what proves each acceptance criterion; the regression test for a bug>

## Risks and rollback
<one-way doors, who is affected, how to roll back>

## Merge order
<multi-repo only: which MR merges first>

## Open questions
1. <only questions that change the approach>
```

Save it to `tickets/<KEY>/SPEC.md`. The ticket waits with `ai-spec-review`
until a human approves (`ai-spec-approved`). Implementation follows the
approved spec; if the code shows the spec was wrong, stop and say so instead
of drifting.
