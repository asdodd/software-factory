---
name: implement-spec
description: "Implement the result of /to-spec and /to-tickets in code."
disable-model-invocation: true
metadata:
  credits:
    author: Matt Pocock
    source: github.com/mattpocock/skills
    commit: 3e16bfa
    license: MIT, see licenses/LICENSE-mattpocock-skills
---

You have been provided a spec. This spec should have tickets associated with it, describing how to implement the spec.

The issue tracker should have been provided to you. If not, tell the user to run `/setup-skills`.

The goal is the entire spec implemented on a single **integration branch**, with every ticket resolved the way the issue tracker closes work.

The tickets are not a list of steps. They are a **task graph** with blocking relationships between them. This means there is always a **frontier** of tickets which are ready to be grabbed.

Do all the work yourself, in this session, one ticket at a time: no subagents (see `AGENTS.md`). Keep your notes short and lean on **context pointers**: the spec, tickets, research notes, and previous commits.

## Steps

1. Read the spec and tickets to understand the task graph.

2. (optional) Explore what the tickets need (relevant codebase files, local documentation) and save short markdown notes outside the repo, so later tickets can reuse them.

3. Create the integration branch. If the issue tracker closes work through PRs, or the user asks for one, open a draft PR after the first ticket's commit (a branch with no commits ahead of main can't open one), marked as closing the spec and tickets.

4. Take the next ticket from the **frontier** and build it on the integration branch: call the Skill tool with `tdd`, then commit, naming the ticket.

5. Mark the ticket done. If that changes the **frontier**, recompute it, then repeat step 4 until no tickets remain.

6. Once all tickets are complete, call the Skill tool with `two-axis-review` on the integration branch. Fix all issues it raises, in one pass.

7. If a draft PR exists, rewrite its body (keeping the closing references), comment the code review's reports on it and mark it ready for review. Otherwise, resolve each ticket the way the issue tracker closes work, and report the integration branch.
