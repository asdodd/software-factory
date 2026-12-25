---
name: workspace
description: Manage the local workspace - clone repos into repos/, fast-forward them, list them, and pull a ticket's text and repos into tickets/. Use when asked to add, sync or list repos, or to pull in a ticket.
argument-hint: add <git-url> [--branch B] | sync | list | ticket <KEY>
---

# Workspace

This repo is the workspace. Start the agent at its root so the kit applies to
every repo under `repos/`. Git runs as the person, with their credentials.

`repos/`, `tickets/`, `worktrees/` and `builds/` stay out of this repo's
history: the kit's `.gitignore` lists them.

Run every guard scan below as a command of its own. Joined to another command,
piped or redirected, it counts as reading the files, and the guard may block it.

## add `<git-url>` [`--name N`] [`--branch B`]

1. The name is `N`, or the URL's last path segment without `.git`. If that
   directory exists for a different repo, use `<group>__<name>`.
2. `git clone [--branch B] <url> repos/<name>` and
   `git -C repos/<name> submodule update --init --recursive --depth 1` if it has submodules.
3. Record it in `repos/README.md` as a row: name, URL, branch.
4. **Proprietary check** before reading anything in it:
   `python3 -B hooks/proprietary-guard.py --scan repos/<name>`. Show the
   summary; ask about `BODY` hits (the person clears them with
   `hooks/proprietary-clear.sh`) and record declined and cleared paths in the
   profile (step 6). The guard hook blocks reads until then.
5. Show `python3 -B -m factory.repo_score repos/<name>`. It scores how ready
   the repo is for an agent from its file names, and says what to add first.
6. `python3 -B -m factory.onboard <name>` says what the factory still needs there. If that
   is a profile or `AGENTS.md`, set the repo up with the `onboard` skill. It needs no sign-off.

## sync [`NAME...`]

For each repo in `repos/README.md` (or the names given): clone it if missing,
otherwise `git -C repos/<name> pull --ff-only`. Report repos that could not
fast-forward instead of forcing them. Then scan each pulled repo again
(`python3 -B hooks/proprietary-guard.py --scan repos/<name>`); only changed
files are checked again.

## list

Show each repo in `repos/README.md`, whether it is cloned, its current branch,
and whether it has uncommitted changes. One shell command for all of them.

## ticket `<KEY>`

1. Fetch the ticket with the available ticket tool (or ask the person to paste
   it). Write `tickets/<KEY>/TICKET.md` with summary, description, acceptance
   criteria, verify steps, the repo field, and the comments. Save attachments
   in `tickets/<KEY>/attachments/` without opening them, then scan them
   (`python3 -B hooks/proprietary-guard.py --scan tickets/<KEY>/TICKET.md
   tickets/<KEY>/attachments`) before reading them.
2. **Check the claim** in one batch: the ticket's assignee and labels, and
   for each repo `git ls-remote --heads <url> ai/<KEY> 'ai/<KEY>-*'` plus any
   open MR from those branches. Then:
   - **Claimed by someone else** (another person's claim comment is the
     newest, another assignee with `ai-claimed` and no claim by yours, or an
     `ai/<KEY>` branch or MR they own): stop. Say who holds it, and when it
     last moved. Never take a claim over on your own: a human releases stale
     ones (`docs/workflow.md`).
   - **Already yours** (assigned to your person, or the newest
     `[factory] claim:` comment is your person's): carry on. If
     `tickets/<KEY>/` is missing, rebuild it from the ticket's state comment,
     the branch and the MR (`factory-step`, "Shared state").
   - **Free:** show the claim (add `ai-claimed`, and assign the ticket to
     your person), and make it after the go-ahead. In a supervised run the
     supervisor has already claimed it.
3. Clone each repo the ticket names (the repo field, then paths or URLs in the
   text). Ask for the clone URL pattern once if only paths are given.

## Repos with their own kit

If a cloned repo has its own `AGENTS.md`, `CLAUDE.md` or `.claude/`, those apply
inside it and override this kit's defaults (see `AGENTS.md`, "Precedence").
Claude Code loads skills only from where the agent started, so read a repo's
`.claude/skills/` yourself when they bear on the task. What the kit knows
about a repo that the repo does not say lives in its profile (the `repo-profile`
skill).
