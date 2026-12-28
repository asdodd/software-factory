---
name: triage
description: Decide whether a ticket is easy, medium or hard and which repos it touches. Use after readiness passes and before implementing; hard tickets need a spec first.
---

# Triage

## Difficulty

**Easy:** one coherent change, the approach is obvious from the ticket and the
code, no interface or data changes others depend on, low risk to roll back.

**Medium:** one coherent change like an easy one, but with more to work out: the
approach takes some reading to find, it reaches into a few modules, or its tests
need new set-up.

**Hard:** any of these - several repos, a public interface or schema change, a
migration or other one-way door, an unclear approach, more than a few modules,
or acceptance criteria that leave real design choices open. Hard tickets get a
spec (the `spec` skill) that a human approves before code is written.

When unsure between easy and medium, say medium. When unsure whether it is hard,
say hard.

Write it as `Difficulty: easy`, `medium` or `hard` in `STATE.md`, and change it
to hard if the ticket turns out hard while you build. The factory gives an easy
ticket one automatic review, and counts one without a difficulty as hard. If the
person switched on Pick by Difficulty, it also decides which model and effort plan
and build the ticket (`docs/models.md`).

## Repos

No ticket has to name a repo. Work out which ones the change needs:

1. Start with those the summary, description or human comments name: a `Repo:`
   line, a path (`data/ingest`), a git-host URL or a name.
2. Read the code, and add each other repo the change needs. What the ticket names is where
   to start, not a limit. Look in the repos in scope first, then in the others that
   `[code.projects]` lists. Leave a named repo alone when it needs no change.
3. With none named, or `Repo: any`, pick from the repos in scope by what the ticket is about and
   what the code shows. Look before you ask.

State which repos and how they were found ("named in the ticket", "picked: ...",
"added: its schema is there") on the ticket, so people can correct it, and list them under
`Repos:` in `STATE.md`. The factory follows the MRs of the repos listed there. The ticket goes
back as "The repo is not identified" only when two or more fit equally well and
the code doesn't tell.

## Output

```json
{"difficulty": "easy|medium|hard", "reason": "<one sentence>", "repos": ["group/name"], "how": "<how they were found>"}
```
