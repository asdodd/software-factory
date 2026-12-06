---
name: implement-tickets
description: "Implement a piece of work based on a spec or set of tickets."
disable-model-invocation: true
metadata:
  credits:
    author: Matt Pocock
    source: github.com/mattpocock/skills
    commit: 3e16bfa
    upstream_name: implement
    license: MIT, see licenses/LICENSE-mattpocock-skills
---

Implement the work described by the user in the spec or tickets.

If the user passes a ticket reference, fetch it (and its spec, if any) from the issue tracker and state its title before starting. If the reference is ambiguous, ask.

Call the Skill tool with "tdd" where possible, at pre-agreed seams.

Run typechecking regularly, single test files regularly, and the full test suite once at the end.

Once done, commit your work to the current branch.

Then call the Skill tool with "two-axis-review" to review the work. Commit any fixes on top.
