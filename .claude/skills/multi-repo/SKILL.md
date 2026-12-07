---
name: multi-repo
description: Work one ticket across several repos - layout, gates per repo, one branch name, one MR per changed repo, merge order. Use when a ticket names or needs more than one repo.
---

# Multi-repo tickets

A bug often needs the app, its quality checks and shared config. Write one
ticket; don't split the work.

- **Layout.** Every repo is cloned under `repos/<name>/` (`group__name` when two
  share a name). Work from the workspace root and refer to each repo by its
  directory.
- **Acceptance criteria per repo.** Make sure the ticket says what each repo
  needs; if not, ask before starting.
- **Triage.** Several repos usually means hard: write a spec with a "Merge
  order" section and get it approved.
- **Profiles.** Read each repo's `repo_profiles/<name>/PROFILE.md` if it exists;
  each repo keeps its own commands and MR format.
- **Gates.** Run the `gates` skill and each repo's own commands per changed
  repo, prefixing failures with the repo. Size limits count all repos together.
- **Branches and MRs.** Every changed repo gets the same branch name
  (`ai/<KEY>`) and its own MR. Each MR names the others and says what must
  merge first (from each repo's profile, "Branches and merge order"; shared
  config usually first). Repos left untouched get nothing. A repo whose
  part is too big for one MR gets a stack (`stacked-mrs`).
- **Ticket comment.** One comment links every MR in merge order.
- **Repos found partway.** If another repo must change, clone it, keep the work
  so far, note it on the ticket, and continue. Ask at most twice.
- **After publishing.** Each MR is handled on its own with the `respond` skill.
