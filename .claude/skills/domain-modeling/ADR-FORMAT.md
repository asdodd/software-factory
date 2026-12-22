# ADR Format

ADRs live in `docs/adr/` and use sequential numbering: `0001-slug.md`, `0002-slug.md`, etc. For a repo the factory works on, `docs/adr/` is under the repo's profile until the team moves the records into the repo (see "Where records live" in the `repo-profile` skill).

Create the `docs/adr/` directory lazily: only when the first ADR is needed.

## Template

```md
# {Short title of the decision}

ID: ADR-{profile}-{NNNN}
Status: Proposed | Accepted | Superseded by {ID}
Applies to: {repo}, {repo}

{1-3 sentences: what's the context, what did we decide, and why.}
```

`{profile}` is the directory the ADR lives under in `repo_profiles/` (a repo,
`shared`, or a group), so the ID stays the same when the record moves into a
repo. `Applies to` is needed only in a shared or group profile; a repo's own
ADR applies to that repo. Keep the three fields as plain `Key: value` lines
so a check can read them.

That's it. An ADR can be a single paragraph. The value is in recording *that* a decision was made and *why*, not in filling out sections.

## Optional sections

Only include these when they add genuine value. Most ADRs won't need them.

- **Considered Options**: only when the rejected alternatives are worth remembering
- **Consequences**: only when non-obvious downstream effects need to be called out

## Status binds agents

| Status | For agents |
|---|---|
| Accepted | Binding. A task that conflicts with it stops and raises the conflict; never work around it. |
| Proposed | Context only. |
| Superseded by {ID} | History only. Follow the successor it names. |

Only a human moves an ADR to Accepted or Superseded. An agent writes new ADRs as Proposed.

## When a decision changes

The code says _what_ the app does, and stays the source of truth for it. An ADR adds _why_. When the code moves on from an ADR, write a new ADR for the new decision, list the old approach in its Considered Options ("we did this, and dropped it, because..."), and set the old ADR's status to `Superseded by {new ID}`. Keep the old file, so anything that links its ID still finds the successor. Delete an ADR only when it fails the bar below.

## Numbering

Scan `docs/adr/` for the highest existing number and increment by one.

## When to offer an ADR

All three of these must be true:

1. **Hard to reverse**: the cost of changing your mind later is meaningful
2. **Surprising without context**: a future reader will look at the code and wonder "why on earth did they do it this way?"
3. **The result of a real trade-off**: there were genuine alternatives and you picked one for specific reasons

If a decision is easy to reverse, skip it: you'll just reverse it. If it's not surprising, nobody will wonder why. If there was no real alternative, there's nothing to record beyond "we did the obvious thing."

### What qualifies

- **Architectural shape.** "We're using a monorepo." "The write model is event-sourced, the read model is projected into Postgres."
- **Integration patterns between contexts.** "Ordering and Billing communicate via domain events, not synchronous HTTP."
- **Technology choices that carry lock-in.** Database, message bus, auth provider, deployment target. Not every library: just the ones that would take a quarter to swap out.
- **Boundary and scope decisions.** "Customer data is owned by the Customer context; other contexts reference it by ID only." The explicit no-s are as valuable as the yes-s.
- **Deliberate deviations from the obvious path.** "We're using manual SQL instead of an ORM because X." Anything where a reasonable reader would assume the opposite. These stop the next engineer from "fixing" something that was deliberate.
- **Constraints not visible in the code.** "We can't use AWS because of compliance requirements." "Response times must be under 200ms because of the partner API contract."
- **Rejected alternatives when the rejection is non-obvious.** If you considered GraphQL and picked REST for subtle reasons, record it; otherwise someone will suggest GraphQL again in six months.
