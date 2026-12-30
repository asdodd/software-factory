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

`REPOS.md` (`repo-profile`), where there is one, says which repos use which, so a change in
one shows what else to look at.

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

## Branches

Only for a repo that `[code.targets]` gives several branches. A ticket says which it is for with a line such as
`Branches: main, release/2.x`. Without one, the run's first text asks you to tell from the ticket: a version it
names, or where the fault shows. Ask only if you can't tell. Write your answer as `Branches:` in `STATE.md`, next to
`Repos:`. The first one listed in the settings is the usual one.

## A run that only triages

When the run's first text says it does only readiness and triage, spend as few requests as
you can: about 4. It decides where the work goes, and the runs after it do the work.

1. **Look once.** Run the command that text gives. With no `TICKET.md`, first fetch the ticket
   into it (`docs/tools.md`), then run the command.
2. **Read a little code,** in one command: the files the ticket names and one search for its
   words. Look once more only when the difficulty or the repos still aren't clear. Read no repo profile,
   run no tests, and design nothing. Still unsure: go by the rule above.
3. **Write both files in one command,** then end with one sentence.
   - `tickets/<KEY>/STATE.md`: `# <KEY> state`, then one line each for `Stage: triage (pass)`, `Next: plan`,
     `Waiting on: nothing`, `Difficulty:`, `Repos:`, `Branches:` (where it has a choice), `Branch: ai/<KEY>`, `Attempts: 0` and `Updated:`, then `## Log`
     with one line that says the reason and how the repos were found.
   - `tickets/<KEY>/handoff.json`: `{"ticket", "goal", "now", "next_step", "acceptance": [{"criterion", "check",
     "status": "fail", "evidence": null}]}`, with a command that proves the criterion as its `check`, or null.

If readiness fails, load `factory-run` and follow its step 2.

## Output

```json
{"difficulty": "easy|medium|hard", "reason": "<one sentence>", "repos": ["group/name"], "how": "<how they were found>"}
```
