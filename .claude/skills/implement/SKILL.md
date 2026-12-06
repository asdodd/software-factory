---
name: implement
description: Implement a ticket in the cloned repos using each repo's own tooling, within the process rules and size limits. Use when doing the code change for a ticket.
---

# Implement

Follow the process rules in `AGENTS.md`. Follow each repo's own instructions
where they differ from the kit (see "Precedence").

## Before writing code

- Read the ticket, the approved spec if any, and the code you will change.
- Read each repo's profile, `repo_profiles/<name>/PROFILE.md`, if it exists: its Build, Test
  and Lint commands, Gotchas and Skill notes for `implement` come first.
- Otherwise find how each repo lints, tests, measures coverage and runs mutation
  testing: its CI file (`.gitlab-ci.yml`, `.github/workflows/`), package
  scripts, `Makefile`, `tox.ini`, `pyproject.toml`, or its own instructions.

## While writing code

- Work on branch `ai/<KEY>` in each repo you change.
- Change only what the ticket asks. Match the surrounding style.
- Add or update tests for the code you change; for a bug, add a regression
  test that fails before the fix.
- Comments explain why, not what. Do not add comments that restate the code.

## Before reporting done

- Run what applies to your change in each repo's directory, and fix what fails.
- Where the repo measures coverage or mutation score, stay at or above its bar.
- Do not change tooling configuration to make a check pass.
- If a check cannot run here (a missing service or credential), name it; the
  repo's CI runs it on the MR.
- If a profile command was wrong or something repo-specific surprised you,
  propose a profile fix with the `repo-profile` skill (`update`).
- Commit in the repo's own message style (see its history and profile). If
  it has none, use conventional commits (`fix(parser): ...`). Every message
  names the ticket key and has a body that says why. One commit per logical
  change, and commit only files you changed. For a bug, the message states
  the root cause, not the symptom.

## Result

End with one of:

```json
{"status": "done", "summary": "<what changed, two sentences>"}
{"status": "needs_info", "questions": ["1. ...", "2. ..."]}
{"status": "needs_repos", "repos": ["group/name"], "summary": "<why>"}
{"status": "blocked", "summary": "<what stops you>"}
```

`needs_repos` means another repo must change too: clone it (the `workspace`
skill), keep the work so far, and continue. Ask at most twice per ticket.
