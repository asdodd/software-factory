---
name: worktree
description: >-
  Work in the ticket's own clone of each repo, keep a warm build tree to build
  in while you edit elsewhere, and share builds of repos a ticket doesn't
  change. Use when starting a ticket, when a full build is slow, or when asked
  to create, list or clean up a ticket's clones.
metadata:
  credits:
    author: Lauren Tan (poteto)
    source: github.com/poteto/noodle
    commit: 82d2921
    license: MIT, see licenses/LICENSE-poteto-noodle
    note: rewritten for plain git; the upstream skill drives Noodle's worktree CLI
---

# Worktree

`repos/<name>/` is the main checkout, which nobody edits. **Each ticket works in
its own clone, `worktrees/<KEY>/<name>/`,** with its own branches, settings and
locks, so tickets in the same repo never meet. In a supervised run the factory
has made it before you start: never edit, build or switch branches in
`repos/<name>/`. In a conversation, make one as soon as a second ticket is open
in the repo. Clones separate tickets from each other, not from the machine: see
`docs/isolated-environment.md` for that.

Starting a ticket, look at the file names in the clone's `.software-factory/TODO/` for to-dos on the code it
will change.

One agent per ticket: never use clones to put several agents on one ticket,
or to start agents yourself (see `AGENTS.md`).

## Layout

```
repos/<name>/                  main checkout, kept on the default branch
worktrees/<KEY>/<name>/        the ticket's own clone, on branch ai/<KEY>
```

`worktrees/` is in the kit's `.gitignore`. Record the path in
`tickets/<KEY>/STATE.md` (`Worktrees:`) so later stages work there. Where another
skill's command says `repos/<name>`, give it this path.

## Commands

Run every command from the workspace root with `git -C`, so the shell never
sits inside a clone.

```bash
# make one that is missing, such as for a repo you find partway (clone it into repos/ first)
python3 -B -m factory.workspaces <KEY> <name>
git -C worktrees/<KEY>/<name> submodule update --init --recursive   # if it has submodules

# run a build or test inside it without changing the shell's directory
(cd worktrees/<KEY>/<name> && <profile test command>)

# before deleting one after the MR is merged or closed: both must print nothing
git -C worktrees/<KEY>/<name> status --short
git -C worktrees/<KEY>/<name> log --oneline ai/<KEY> --not --remotes
```

It starts at the newest default branch, or at `ai/<KEY>` if that was pushed. If the
profile targets another branch, move yours there before your first commit:
`git -C worktrees/<KEY>/<name> reset --hard origin/<target>`.

Build directories, virtualenvs and caches live inside the clone, so a
fresh clone may need the profile's setup steps (for example a new CMake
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
   `git -C builds/<name>/src fetch "$PWD/worktrees/<KEY>/<name>" ai/<KEY>` and
   `git -C builds/<name>/src checkout --detach FETCH_HEAD`.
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

- **Never `cd` into a clone in a plain command.** If the shell is inside
  it when it is removed, the shell breaks. Use a subshell `( cd ... && ... )`,
  `git -C`, or absolute paths.
- Delete a clone only when its branch is merged, or the MR is closed and the
  person agrees. One with uncommitted or unpushed work: report it instead.

## Stale clones

At the start of a conversation, look at each folder in `worktrees/`:

1. **Merged:** delete it.
2. **Unmerged commits:** report it and let the person decide.
3. **No commits** (left over from an abandoned session): delete it.
