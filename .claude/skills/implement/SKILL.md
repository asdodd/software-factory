---
name: implement
description: Implement a ticket in the cloned repos using each repo's own tooling, within the process rules. Use when doing the code change for a ticket.
---

# Implement

Follow the process rules in `AGENTS.md`. Follow each repo's own instructions
where they differ from the kit (see "Precedence").

## Before writing code

- Read the ticket, the approved spec if any, and the code you will change.
- Read each repo's profile (`repo-profile`), if it has one: its Build, Test
  and Lint commands, Gotchas and Skill notes for `implement` come first.
- Look at the file names in the repo's `.software-factory/TODO/`, and read
  those on the code you will change. Delete the section of one you finish,
  and the file with its last section.
- Otherwise find how each repo lints, tests, measures coverage and runs mutation
  testing: its CI file (`.gitlab-ci.yml`, `.github/workflows/`), package
  scripts, `Makefile`, `tox.ini`, `pyproject.toml`, or its own instructions.

- Run `python3 -B -m factory.acceptance <KEY> --dir repos/<name> --before`. A
  check that already passes can't prove the change: fix the check first.

## While writing code

- Work on branch `ai/<KEY>` in each repo you change. If the spec has a
  `## Stack`, follow the `stacked-mrs` skill: one branch per part, built in
  order.
- Change only what the ticket asks. Match the surrounding style.
- Add or update tests for the code you change; for a bug, add a regression
  test that fails before the fix.
- Comments explain why, not what. Do not add comments that restate the code.

### Reuse before you write

Agents tend to write a new function that does the same thing as one that
already exists, under a different name and shape. Before adding a function,
class, helper or constant:

1. Search the repo for one that already does the job: by name, by the
   behaviour (`git grep` for the key call or literal), and by shape
   (`ast-grep`).
2. Read the candidate's code before deciding. Don't judge it from its name
   or signature.
3. Use it, or extend it if the change is small and in scope. Write a new one
   only if nothing fits, and say why in the commit body when an obvious
   candidate existed.

### Write like the repo, not like an AI

Leave these out unless the ticket or the repo's code asks for them:

- **Comments** that restate the code, narrate the change ("now handles X",
  "added for PROJ-123"), or label obvious sections. Keep comments that say
  why: a constraint, a trade-off, a workaround and its cause. If your change makes
  an existing comment wrong, correct it in place; `gates` allows that.
- **Swallowed errors.** No `except: pass`, `except Exception` that logs and
  carries on, or `catch (...) {}`. Catch the specific error you can handle,
  and let the rest propagate.
- **Defensive checks for states that can't happen.** Validate at the
  boundary where data comes in (see `type-safety`), and trust it inside.
- **Speculative structure:** an interface with one implementation, a
  factory for one product, a parameter or config flag nobody asked for, a
  compatibility shim or fallback for a case that doesn't exist.
- **Code in the wrong place.** Put new code next to its only caller, or in
  the module that owns the concept. Don't create a new `utils` file or
  module for one use.
- **Leftovers:** dead code, commented-out code, debug prints, and
  reformatting of lines the change doesn't otherwise touch.

## Speed

Waiting is the main cost after requests. Never sit idle on a build or test
run, and get each answer from the smallest run that gives it.

- **Work while it runs.** Start any build or test run that takes more than
  a minute in the background, and keep editing, reading or writing
  `TEST.md`. Claude Code tells you when a background job finishes, so don't
  poll. In Codex, run `nohup <cmd> > <log> 2>&1 &` and read the log when
  you next need the result. For long builds,
  use a separate build checkout (`worktree`, "Build while you edit").
- **Narrowest first.** Build only the target under test (`cmake --build
  <dir> --target <name>`, `ninja <name>`). Run only that test (`ctest -R
  <name>`, `<test-binary> --gtest_filter=<Suite.Name>`,
  `pytest <path>::<test> -x`). Then run its module, and the full suite and
  lint once at the end, in the background. Re-run only the failures with
  `pytest --lf` or `ctest --rerun-failed`.
- **Parallel only with what is installed.** Use `ctest -j`, `make -j` or
  `pytest -n auto` only if the repo already has pytest-xdist. Never add a
  dependency or change test config to go faster.
- **Incremental, never clean, unless a build looks stale.** Reuse the build
  directory. Use the warm build tree, the compiler cache and the prebuilt
  repos the ticket didn't change (`worktree`, "Shared builds").
- **One request, one verdict.** Chain build, test and lint into one command,
  or into a script at `tickets/<KEY>/check.sh` that you re-run. Print a
  summary (exit codes, the failing test names, the last 30 lines) instead of
  the whole log.
- **Write the commands down.** Note in the profile's Build and Test
  sections how long each one took, the targets and test subsets that worked,
  and anything else that saved time, so the next ticket starts there.

## Before reporting done

- Run what applies to your change in each repo's directory, and fix what fails.
- Where the repo measures coverage or mutation score, stay at or above its bar.
- Run the acceptance checks again without `--before`; all of them must pass.
- Do not change tooling configuration to make a check pass.
- To see whether a check also fails on the target branch, run it in an export of
  that branch: `d=$(mktemp -d) && git archive origin/<target> | tar x -C "$d"`.
  Never stash your work for it: a run that is stopped there leaves the change in
  the stash and a clean-looking clone.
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
