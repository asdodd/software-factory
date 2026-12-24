---
name: repo-profile
description: Keep a per-repo profile in repo_profiles/<name>/PROFILE.md - how to build, test, lint, run, deploy and monitor the repo, its MR format, merge order, extra protected paths, conventions, gotchas and repo-specific notes for kit skills. Use when a repo is added to the workspace, before working in a repo, when a run hits a repo-specific surprise, or when asked to draft, show or update a profile.
argument-hint: draft <name> | show <name> | update <name>
---

# Repo profile

A profile is what this kit knows about one repo that the repo itself does not
say. It lives in this kit, at `repo_profiles/<name>/PROFILE.md`, where `<name>` is
the repo's directory under `repos/`. The repo's own files are never edited to
hold it. Sections follow `repo_profiles/TEMPLATE.md`.

## How profiles are used

Before working in `repos/<name>/`, read `repo_profiles/<name>/PROFILE.md` if it
exists, in the same request as the repo's own `AGENTS.md`, `CLAUDE.md` and
`CONTRIBUTING.md`. Each skill then takes what it needs:

| Section | Used by |
|---|---|
| Build, Test, Lint and format, Run | `implement`, `tdd`, `gates` (repo commands), `diagnosing-bugs` |
| Speed | `implement`, `worktree`, `retro` |
| Deploy | `deploy` |
| Monitor | `monitor` |
| MR format | `pr`, and `gates` (which sections the MR must have) |
| Plans and decisions, and the records beside `PROFILE.md` | `spec`, `domain-modeling`, `maintain`, `review` |
| Branches and merge order | `factory-run`, `multi-repo`, `pr`, `respond`, `review` |
| Protected paths | `gates` (added to the kit's list) |
| Conventions | `review` |
| Gotchas | read before writing code |
| Skill notes | the skill each note names |

Order when sources disagree: the repo's own files, then the profile, then the
kit. If the profile contradicts the repo (a renamed command, a new template),
follow the repo and propose a profile fix. A profile never changes the process
rules in `AGENTS.md` and never weakens a gate: it may add protected paths and
choose the MR sections, nothing more.

## Where records live

Agents can't ask anyone why the code is the way it is, so the profile also
holds the records the code can't carry: vocabulary (`GLOSSARY.md`), ADRs and
constraints (`docs/adr/`, `domain-modeling`), and for cross-repo profiles,
customer decisions (`docs/customer-decisions/`), external interface
agreements (`docs/interfaces/`: who may change each one, and with whose
approval) and the ownership map (`OWNERS.md`: who owns, approves and answers
for each service).

| Scope | Directory | Holds |
|---|---|---|
| One repo | `repo_profiles/<name>/` | `PROFILE.md`, `GLOSSARY.md`, `docs/adr/` |
| Every repo | `repo_profiles/shared/` | Cross-repo ADRs, customer decisions, interface agreements, `OWNERS.md` |
| Some repos | `repo_profiles/<name>+<name>/`, named for the repos it covers | The same, for the repos it names |

If the repo already keeps one of these records itself, use the repo's and
don't start a copy here. Create the files lazily, when there is a first
record to write.

- **Same paths as in the repo.** A repo profile uses the file names and
  relative paths the records would have inside the repo, so moving them in is
  a copy. `PROFILE.md` stays behind.
- **Link by ID, never copy.** Every ADR and customer decision has a stable ID
  and an `Applies to` list. Find the cross-repo decisions for a repo by
  searching `Applies to` in `shared/` and the group profiles that name it;
  don't keep a hand-written list of them in `PROFILE.md`.
- **Refine, never contradict.** A repo record may narrow a cross-repo
  decision, never contradict it. If two records disagree, stop and raise it.
- **Only humans accept.** Agents propose changes to any profile through an
  MR on this repo; a human accepts them.
- **A changed cross-repo decision reaches each repo.** When one changes, draft
  a ticket with `intake` for each repo in its `Applies to`.

## draft `<name>`

1. Read, in one shell command, whatever of these exists in `repos/<name>/`:
   `README*`, `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING*`, `CODEOWNERS`,
   `.gitlab-ci.yml`, `.github/workflows/*`, `Jenkinsfile`, `Makefile`,
   `CMakeLists.txt`, `CMakePresets.json`, `conanfile.*`, `pyproject.toml`,
   `setup.cfg`, `tox.ini`, `noxfile.py`, `requirements*.txt`,
   `.pre-commit-config.yaml`, `.gitlab/merge_request_templates/*`,
   `.github/pull_request_template.md`, `docs/` index files, deploy scripts,
   `Dockerfile`, release or packaging config, and any runbook. Also
   `git -C repos/<name> log -5 --oneline` and the default branch.
2. Fill `repo_profiles/TEMPLATE.md` from what you found. Prefer the commands CI
   runs; they are the ones that must pass. Mark every command you have not run
   "(unverified)". Leave out sections you found nothing for.
3. Offer to verify: run the build and the fast tests (in the background when
   slow), then drop "(unverified)" from what worked and note what did not.
4. Write the file and open its MR without asking first. Put what you couldn't
   tell (for example, which MR format the team wants) in the MR as numbered
   questions, and leave those sections out until they are answered. The `new docs`
   gate stops a new profile: pass `--allow "new docs=a new repo profile"`.

## show `<name>`

Print the profile, and say what is stale: commands that no longer exist in the
repo, a template path that moved, a "Last checked" commit far behind the
default branch, and any repo path that the profile or its records name but
`git -C repos/<name> ls-files` no longer lists.

## update `<name>`

When a run hits something repo-specific (a build step the profile missed, an
MR the team asked to reformat, a flaky test), make the smallest edit to the
profile, and name in the MR the run that showed it. Adding a line needs no
sign-off. Ask before removing or changing a rule in it. Update "Last checked". Profiles are part of this kit, so changes
reach the team the same way as skill changes: on a branch and through an MR
here, never pushed straight to the default branch.

## When the team wants to own it

If a repo's team would rather keep this themselves, the same content can move
into the repo's own `AGENTS.md`, which already takes precedence. Then delete
the profile here, so there is one home for each fact.
