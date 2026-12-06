---
name: workspace
description: Manage the local workspace - clone repos into repos/, fast-forward them, list them, and pull a ticket's text and repos into tickets/. Use when asked to add, sync or list repos, or to pull in a ticket.
argument-hint: add <git-url> [--branch B] | sync | list | ticket <KEY>
---

# Workspace

This repo is the workspace. Start the agent at its root so the kit applies to
every repo under `repos/`. Git runs as the person, with their credentials.

Keep `repos/` and `tickets/` out of this repo's history: make sure both are in
`.git/info/exclude` (create the lines if missing).

## add `<git-url>` [`--name N`] [`--branch B`]

1. The name is `N`, or the URL's last path segment without `.git`. If that
   directory exists for a different repo, use `<group>__<name>`.
2. `git clone [--branch B] <url> repos/<name>` and
   `git -C repos/<name> submodule update --init --recursive --depth 1` if it has submodules.
3. Record it in `repos/README.md` as a row: name, URL, branch.
4. If `repo_profiles/<name>/PROFILE.md` does not exist, draft one with the
   `repo-profile` skill and show it. Write it only after the person confirms.

## sync [`NAME...`]

For each repo in `repos/README.md` (or the names given): clone it if missing,
otherwise `git -C repos/<name> pull --ff-only`. Report repos that could not
fast-forward instead of forcing them.

## list

Show each repo in `repos/README.md`, whether it is cloned, its current branch,
and whether it has uncommitted changes. One shell command for all of them.

## ticket `<KEY>`

1. Fetch the ticket with the available ticket tool (or ask the person to paste
   it). Write `tickets/<KEY>/TICKET.md` with summary, description, acceptance
   criteria, verify steps, the repo field, and the comments. Save attachments
   beside it.
2. Clone each repo the ticket names (the repo field, then paths or URLs in the
   text). Ask for the clone URL pattern once if only paths are given.

## Repos with their own kit

If a cloned repo has its own `AGENTS.md`, `CLAUDE.md` or `.claude/`, those apply
inside it and override this kit's defaults (see `AGENTS.md`, "Precedence").
Claude Code loads skills only from where the agent started, so read a repo's
`.claude/skills/` yourself when they bear on the task. What the kit knows
about a repo that the repo does not say lives in `repo_profiles/<name>/PROFILE.md`
(the `repo-profile` skill).
