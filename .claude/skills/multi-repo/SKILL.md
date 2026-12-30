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
- **Acceptance criteria per repo.** Say in the plan what each repo needs. The
  ticket needn't: ask only when its goal leaves that open.
- **Triage.** Several repos usually means hard: write a spec with a "Merge
  order" section and get it approved.
- **Profiles.** Read each repo's profile (`repo-profile`) if it has one;
  each repo keeps its own commands and MR format.
- **Gates.** Run the `gates` skill and each repo's own commands per changed
  repo, prefixing failures with the repo.
- **Branches and MRs.** Every changed repo gets the same branch name
  (`ai/<KEY>`) and its own MR. Each MR names the others and says what must
  merge first (from `REPOS.md` or each repo's profile, "Branches and merge order"; shared
  config usually first). Repos left untouched get nothing.
- **Branch-only repos.** A repo listed in `[code] branch_only` (the run's first
  text or `adopt` names them) is
  someone else's, such as a subcontractor's. Run the gates and push
  `ai/<KEY>` as usual, but open no MR until a person asks for it (`respond`,
  "Branches without an MR"). The other MRs name the branch and say if they
  depend on it.
- **Ticket comment.** One comment links every MR in merge order, then every
  branch that has no MR.
- **Repos found partway.** If another repo must change, clone it, keep the work
  so far, say on the ticket which one and why, and continue. That needs no go-ahead. In a supervised
  run, add its name in `[code.projects]` (`factory.toml`) to `Repos:` in `STATE.md`,
  so the supervisor watches its MR too. If it has no entry there, ask the person to
  add one before you push to it.
- **After publishing.** Each MR is handled on its own with the `respond` skill.
