---
name: gates
description: Mechanical checks a diff must pass before anything is pushed - protected paths, skipped or deleted tests, added suppressions, swallowed errors, debug leftovers, unrelated churn, symlinks, submodules, comments, docs, PR sections, and the repo's own commands. Use before pushing or opening an MR, and to check someone's change.
---

# Gates

Run this from the kit's root, once per changed repo:

```bash
python3 -B -m factory.gates --repo repos/<name> --base origin/<target> --mr tickets/<KEY>/MR.md --run "<lint command>" --run "<test command>"
```

Leave out `--mr` until the description is written; run it again with `--mr`
before publishing. The gates find the repo's profile themselves and take its
protected paths and required MR sections as the target branch has them, plus
any the branch adds. The profile lists sections under `## Required MR
sections`, one ``- `Name` `` bullet each; any other bullet there, or none,
fails `mr sections`. For a profile that names them some
other way, pass each with `--section "<name>"`.

| Gate | Fails when |
|---|---|
| `protected paths` | CI config, `CODEOWNERS`, lint or test config, or a path the profile protects changes. `pyproject.toml` and `package.json` are not on the list because they hold more than config: check by eye that their lint and test sections didn't change. |
| `symlinks`, `submodules` | One is added or changed. |
| `deleted tests`, `skip markers` | A test file is deleted, or a line that skips a test is added. |
| `suppressions` | A line silences a check (`noqa`, `type: ignore`, `NOLINT` and the like). |
| `swallowed errors` | A handler for every error does nothing. |
| `debug leftovers` | `breakpoint()`, `pdb`, `debugger;` or a `[DEBUG-` tag from `diagnosing-bugs`. |
| `images` | The text in an image that a commit of the branch adds holds a marking. Without `tesseract` it passes and says which images weren't checked. |
| `unrelated churn` | A file changed only in whitespace. |
| `comments` | A comment is not a tool directive, a license header, a short why-comment that links an ADR or ticket, or a correction of a comment the same hunk removes; or most of the added code is comments. |
| `new docs` | A new `.md`, `.rst` or `.txt` file, other than a to-do file or `.software-factory/NOT_PLANNED.md`. |
| `to-do files` | A touched file in `.software-factory/TODO/` fails `factory.todo check`, or is in a repo listed in `[code] branch_only`. |
| `guarded files` | In this kit, the guard, gates, merge rules or `evals/cases/` change, and the ticket that the branch `ai/<KEY>` names has no `May change:` line for that kind, can't be read, or isn't the ticket of this run or clone. |
| `replay scores` | In this kit, `AGENTS.md`, a skill or `docs/models.md` changes, and the MR's `## Replay scores` section has neither the table `factory.replay compare` prints nor a line `Not run: <reason>`. Only a person can run `compare`: in a session, give that as the reason, with the command. |
| `mr sections` | The MR description lacks a section the profile lists (without a list: of `--section`, else of the `pr` template), or one that `--section` adds. |
| `profile rules` | The MR description doesn't name, in backticks, a protected path its change adds to or removes from a profile. |
| `repo commands` | A `--run` command fails. |

There is no size gate.

## Exceptions

When the ticket itself asks for what a gate blocks, or the commit body explains
why a check is wrong here, pass `--allow "<gate>=<reason>"`. The reason is
printed; copy it into the MR description. `mr sections`, `profile rules`,
`repo commands`, `guarded files` and `replay scores` have no exceptions. In an unattended run, only a person's event can grant one,
except `new docs` for a new profile (`repo-profile`, "Where a profile lives"), which never needs asking.

Failures go back to the implementer verbatim. A gate that can't be fixed
within the ticket makes the ticket `blocked`, with the reason, for a human to
decide.
