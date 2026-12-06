---
name: gates
description: Mechanical checks a diff must pass before anything is pushed - protected paths, skipped or deleted tests, symlinks, submodules, size, comments, docs, PR sections, and the repo's own commands. Use before pushing or opening an MR, and to check someone's change.
---

# Gates

Run these against `git diff <base>...HEAD` in every changed repo. Gather the
facts in one shell command per repo (`git diff --name-status`, `--numstat`,
`--summary`, and the added lines), then judge. Any failure blocks the push.

| Gate | Fails when |
|---|---|
| Protected paths | A changed path is CI config (`.gitlab-ci.yml`, `.github/**`, `Jenkinsfile`), `CODEOWNERS`, lint or test config (`.ruff.toml`, `ruff.toml`, `.eslintrc*`, `pytest.ini`, `tox.ini`, `setup.cfg`, `jest.config.*`, `.pre-commit-config.yaml`), or a path the repo, its profile's Protected paths, or the person protects - unless the ticket asks for that change. |
| Symlinks | A symlink is added or changed (mode `120000`). |
| Submodules | A submodule pointer or its contents change, unless the ticket asks. |
| Deleted tests | A test file is deleted. |
| Skip markers | An added line contains `@pytest.mark.skip`, `@unittest.skip`, `pytest.skip(`, `it.skip(`, `describe.skip(`, `xit(`, `@Disabled`, `t.Skip(`, or `#[ignore]`. |
| Size | More than 15 files or 600 changed lines for the ticket (or the limit agreed for it). |
| Comment density | Added code is mostly comments, or comments restate the code. |
| New docs | A new `.md`/`.rst`/`.txt` doc file the ticket did not ask for. |
| PR sections | The MR description lacks a required section: the profile's MR format if it names sections, otherwise the `pr` template. |
| Repo commands | The repo's own lint, test or verify command fails (the profile's Build, Test and Lint commands when it has them). |

## Output

```
gates: pass | fail
<repo>: <failure>     # one line each, prefixed by repo for multi-repo tickets
```

A profile (`repo_profiles/<name>/PROFILE.md`) can add to these gates, never remove
or weaken one.

Failures go back to the implementer verbatim. A gate that the implementer
cannot fix within the ticket (for example the ticket really needs a CI change)
makes the ticket `blocked`, with the reason, for a human to decide.
