---
name: gates
description: Mechanical checks a diff must pass before anything is pushed - protected paths, skipped or deleted tests, added suppressions, swallowed errors, debug leftovers, unrelated churn, symlinks, submodules, size, comments, docs, PR sections, and the repo's own commands. Use before pushing or opening an MR, and to check someone's change.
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
| Size | More than 15 files or 600 changed lines in the MR (or the limit agreed for the ticket). In a stack, each part is gated against the part below it (`stacked-mrs`). |
| Suppressions | An added line silences a check: `# noqa`, `# type: ignore`, `# pylint: disable`, `# pragma: no cover`, `// NOLINT`, `#pragma warning(disable`, `#pragma GCC diagnostic ignored`. Like a skip marker, this weakens a check, so it fails unless the ticket asks for it or the commit body explains why the check is wrong here. |
| Swallowed errors | An added handler does nothing: `except:` or `except Exception:` followed by `pass`, `...` or `continue`, or an empty `catch (...) {}`. |
| Debug leftovers | An added line contains `breakpoint()`, `import pdb`, `pdb.set_trace`, or a `[DEBUG-` tag from `diagnosing-bugs`. |
| Unrelated churn | Whitespace-only or formatting-only hunks in lines the change doesn't otherwise touch. Compare `git diff --stat` with `git diff -w --stat`, then revert the noise unless the ticket is a formatting change. |
| Comments | `python3 -B -m factory.comments --repo repos/<name> --base <base>`, run from this kit, prints `comments: fail`. It allows only tool directives, license headers and a short why-comment that links an ADR or ticket, and it fails any comment that explains a deletion. Also fails when added code is mostly comments, even allowed ones. |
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
