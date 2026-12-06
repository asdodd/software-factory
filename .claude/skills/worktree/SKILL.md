---
name: worktree
description: >-
  Keep each ticket in its own git worktree, so a ticket paused for approval or
  review never shares a checkout with the next one. Use when starting a ticket
  in a repo that already has another ticket in flight, or when asked to create,
  list or clean up worktrees.
metadata:
  credits:
    author: Lauren Tan (poteto)
    source: github.com/poteto/noodle
    commit: 82d2921
    license: MIT, see licenses/LICENSE-poteto-noodle
    note: rewritten for plain git; the upstream skill drives Noodle's worktree CLI
---

# Worktree

`repos/<name>/` is the main checkout. When a ticket waits on people (plan
approval, MR review) and another ticket starts in the same repo, put each
ticket in its own linked worktree. Then branches, build output and
uncommitted files never mix. Worktrees isolate tickets from each other, not
from the machine: see `docs/isolated-environment.md` for that.

One agent, one session: never use worktrees to run agents in parallel (see
`AGENTS.md`).

## Layout

```
repos/<name>/                  main checkout, kept on the default branch
worktrees/<KEY>/<name>/        one per ticket and repo, on branch ai/<KEY>
```

`worktrees/` is in the kit's `.gitignore`. Record the path in
`tickets/<KEY>/STATE.md` (`Worktrees:`) so later stages work there.

## Commands

Run every command from the workspace root with `git -C`, so the shell never
sits inside a worktree.

```bash
# create (one per repo the ticket changes)
git -C repos/<name> fetch origin
git -C repos/<name> worktree add ../../worktrees/<KEY>/<name> -b ai/<KEY> origin/<target>

# list, with each one's branch
git -C repos/<name> worktree list

# run a build or test inside it without changing the shell's directory
(cd worktrees/<KEY>/<name> && <profile test command>)

# remove after the MR is merged or closed (refuses if there are uncommitted changes)
git -C repos/<name> worktree remove ../../worktrees/<KEY>/<name>
git -C repos/<name> worktree prune
```

Build directories, virtualenvs and caches live inside the worktree, so a
fresh worktree may need the profile's setup steps (for example a new CMake
build directory or `pip install -e .`) before its first test run.

## Safety

- **Never `cd` into a worktree in a plain command.** If the shell is inside
  it when it is removed, the shell breaks. Use a subshell `( cd ... && ... )`,
  `git -C`, or absolute paths.
- Remove a worktree only when its branch is merged, or the MR is closed and
  the person agrees. Never `--force` a removal that has uncommitted work:
  report it instead.
- A branch can be checked out in only one worktree at a time. To look at
  `ai/<KEY>` in the main checkout, remove the worktree first.

## Stale worktrees

At the start of a session, run `git -C repos/<name> worktree list` for each
repo. For each worktree:

1. **Merged:** remove it.
2. **Unmerged commits:** report it and let the person decide.
3. **No commits** (left over from an abandoned session): remove it.
