# Customer decision format

A customer decision is a requirement, waiver, clarification or accepted risk
that someone outside the team decided. The team doesn't own it, so agents
never treat it as a preference: it binds until its owner supersedes it. A
choice the team owns is an ADR instead ([ADR-FORMAT.md](./ADR-FORMAT.md)).

Customer decisions live in a shared or group profile, one file each:
`repo_profiles/<profile>/docs/customer-decisions/0001-slug.md`.

## Template

```md
# {Short title of what was decided}

ID: CD-{profile}-{NNNN}
Status: Active | Superseded by {ID}
Applies to: {repo}, {repo}
Decided by: {role or person}, {YYYY-MM-DD}
Source: {where the record lives: email, meeting record; a pointer, never a paste}
Owner: {who on the team keeps it current}
Review by: {YYYY-MM-DD}
Linked: {tickets, specs, tests that depend on it}

{1-3 sentences: what was decided and what it requires of the code.}
```

## Rules

- **Point, don't paste.** Keep the full source where it already lives. On the
  classified side, write only a short summary at the right marking.
- **Link what depends on it.** Add each ticket, spec and test that relies on
  the decision to `Linked`, so the chain from customer decision to spec, code
  and test can be followed.
- **Only its owner supersedes it.** An agent never changes `Status`. A task
  that conflicts with an active decision stops and raises it.
- **Past its review date,** say so when it comes up in a ticket, and keep
  following it until the owner decides.
