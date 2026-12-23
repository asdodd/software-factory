---
name: worktree
description: >-
  Keep each ticket in its own git worktree, keep a warm build tree to build in
  while you edit elsewhere, and share builds of repos a ticket doesn't change.
  Use when starting a ticket in a repo that already has another ticket in
  flight, when a full build is slow, or when asked to create, list or clean up
  worktrees.
metadata:
  credits:
    author: Lauren Tan (poteto)
    source: github.com/poteto/noodle
    commit: 82d2921
    license: MIT, see licenses/LICENSE-poteto-noodle
    note: rewritten for plain git; the upstream skill drives Noodle's worktree CLI
---

# Worktree

`repos/<name>/` is the main checkout. **In a supervised run, always work in the
ticket's own linked worktree, and never edit, build or switch branches in
`repos/<name>/`:** the factory may have an agent on another ticket in the same
repo right now (`max_agents`). In a conversation, use one as soon as a second
ticket is open in the repo. Then branches, build output and uncommitted files
never mix. Worktrees isolate tickets from each other, not
from the machine: see `docs/isolated-environment.md` for that.

One agent per ticket: never use worktrees to put several agents on one ticket,
or to start agents yourself (see `AGENTS.md`).

## Layout

```
repos/<name>/                  main checkout, kept on the default branch
worktrees/<KEY>/<name>/        one per ticket and repo, on branch ai/<KEY>
```

`worktrees/` is in the kit's `.gitignore`. Record the path in
`tickets/<KEY>/STATE.md` (`Worktrees:`) so later stages work there. Where another
skill's command says `repos/<name>`, give it this path.

## Commands

Run every command from the workspace root with `git -C`, so the shell never
sits inside a worktree.

```bash
# create (one per repo the ticket changes)
git -C repos/<name> fetch origin
git -C repos/<name> worktree add ../../worktrees/<KEY>/<name> -b ai/<KEY> origin/<target>
# ai/<KEY> exists already: leave out -b, and it must not be checked out in repos/<name>

# "cannot lock ref" or "index.lock" means another ticket's agent is doing the same; run it again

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

## Build while you edit

When a full build takes more than a few minutes, keep one **build tree**
per repo, separate from the checkouts you edit in, and never edit inside it.
Tickets take turns with it. `mkdir builds/<name>/in-use-by-<KEY>` before the
first build and `rmdir` it at the end of the run; if another ticket's is there,
build in your own worktree instead.

```
builds/<name>/src/             build tree: a detached worktree, never edited
builds/<name>/src/<build-dir>  its build directory, kept warm between tickets
```

1. **Set it up once:**
   `git -C repos/<name> worktree add --detach ../../builds/<name>/src origin/<target>`,
   then run the profile's full build there, in the background.
2. **Edit elsewhere.** Make changes in the ticket's checkout
   (`worktrees/<KEY>/<name>` or `repos/<name>`) while the build runs.
3. **When the build finishes,** commit the work so far on `ai/<KEY>`
   (nothing is pushed yet, so work-in-progress commits are fine). Make
   them with `git commit --fixup=<commit>`, and fold them in before publish
   with `GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash <base>`, which
   runs without an editor. Then move the build tree to it:
   `git -C builds/<name>/src checkout --detach ai/<KEY>`.
   Git rewrites only the files that differ, so their timestamps are the only
   ones that change.
4. **Rebuild incrementally** in the build tree (the profile's incremental
   command, or a single target). Only the changed files and their dependents
   recompile. Run the tests there, and keep editing in the ticket checkout
   while they run.
5. **Repeat** steps 3 and 4 for each round. The next ticket starts from this
   warm tree: check out its branch the same way, instead of building a new
   worktree from scratch.

`--detach` is needed because a branch can be checked out in only one
worktree at a time. If the build tree ever has local changes, something
edited it by mistake: run `git -C builds/<name>/src status`, and reset it
only with the person's agreement.

## Shared builds

- **Repos the ticket doesn't change.** If this repo builds against another
  repo that the ticket leaves alone (a shared library, a config package),
  build and install that repo once for each of its commits, under
  `builds/<dep>/<short-sha>/` (install prefix, wheel or package). Point the
  ticket's build at it (`-DCMAKE_PREFIX_PATH=...`, or `pip install` the
  wheel). Reuse it until `workspace sync` moves that repo to a new commit.
- **Compiler cache.** If `ccache` or `sccache` is already installed, turn it
  on from the command line, not by editing build files:
  `-DCMAKE_CXX_COMPILER_LAUNCHER=ccache`. Set `CCACHE_BASEDIR` to the
  workspace root so that checkouts at different paths still hit the cache.
  Don't install new tools without asking.
- **Python dependencies.** Reuse one virtualenv per repo per lockfile
  (`builds/<name>/venv-<lockfile-hash>/`) for the dependencies. Install the
  package under test from the checkout you are testing.

`builds/` is in the kit's `.gitignore`. Note what worked in the repo
profile's "Speed" section.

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
