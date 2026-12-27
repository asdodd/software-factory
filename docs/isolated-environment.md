# Running the factory in an isolated environment

How to set up the remote machine the factory runs on, so the agent can work
on its tickets and nothing else. It is written before we have access to that
machine: anything marked **(check)** must be confirmed there, and the
checklist at the end lists what to find out first.

## What isolation is for

1. **Credentials.** The agent can push only `ai/*` branches and comment on
   tickets. It cannot merge, change settings, or reach anything else.
2. **Machine.** One ticket's work can't damage the machine, other users'
   files, or another ticket.
3. **Reproducibility.** Builds and tests run on the same toolchain as CI, so
   "passes here, fails in CI" is rare.
4. **Reset.** A ticket, or the whole workspace, can be wiped and rebuilt in
   minutes.

The rules in `AGENTS.md` ("never merge", "push only `ai/<ticket>`") are only
instructions. The layers below make them hold even when the agent gets them
wrong, so set them up from the outside in.

## Layer 1: enforce on the server (most important)

Do this first: it holds whatever happens on the machine.

- **Protected branches.** In GitLab, protect `main` and release branches:
  no one pushes directly, and only Maintainers merge. Require at least one
  approval if your GitLab tier supports it.
- **An account just for the agent.** A project or group access token, or a
  bot user, with the **Developer** role. Developers can push unprotected
  branches such as `ai/*` and open MRs, but can't push or merge to protected
  branches. Scopes: `api` (needed to open MRs and comment), `read_repository`
  and `write_repository`, and nothing admin.
- **Push rule (check).** If your GitLab supports branch-name push rules,
  allow only `^ai/` for the bot. Otherwise the protected branches are enough.
- **Jira.** A bot account that can comment and edit labels on the projects
  in scope, and has no "Transition Issues" or "Close Issues"
  permission, so it can't close a ticket. It can't change workflows or delete issues either.
- **API gateway.** Its own key for the factory, with a request quota, so a
  runaway session hits a limit and doesn't eat everyone's budget.

## Layer 2: a separate account on the machine

- **A dedicated user** (for example `factory`), with its own home directory,
  that is not in `sudo` or `docker` groups unless Layer 3 needs `docker`.
  The agent then can't read your SSH keys, shell history or other projects.
- **Its tokens only.** Put the Layer 1 tokens in a file in that home, owned
  by it and readable by no one else (`chmod 600`), loaded as environment
  variables. Never put them in the workspace, a repo or `settings.json`.
- **Survives disconnects.** Run Claude Code inside `tmux` or `screen`. A
  long build or a session waiting on you then outlives your connection.

## Layer 3: a container per workspace (recommended)

Run Claude Code and the builds inside a container started from **the same
image CI uses** (or an image built from it, with Claude Code added).
Toolchains then match CI by construction.

```bash
docker run -it --rm \
  --name factory \
  --user "$(id -u):$(id -g)" \
  -v /srv/factory/workspace:/workspace \
  -v /srv/factory/home:/home/factory \
  --env-file /srv/factory/secrets.env \
  --network factory-net \
  -w /workspace \
  <ci-image-with-claude-code> \
  claude
```

- **Mounts:** mount only the workspace (this repo, with `repos/`,
  `worktrees/` and `tickets/` inside it) and a home for Claude Code's own
  settings. Don't mount the Docker socket or anything from the host's home.
- **Network** `factory-net` allows only the git host, Jira, the API
  gateway, and the package mirror. On a closed network that may already be
  all there is **(check)**.
- **Restarts:** stopping the container loses nothing outside the mounts,
  so a fresh container is the reset for the environment.
- **No Docker or Podman?** Use Layer 2 only, plus Claude Code's own sandbox
  for Bash commands, if the installed version has it (`/sandbox`) **(check)**.

## Layer 4: inside the workspace

- **A clone per ticket.** Each ticket has its own clone of each repo,
  `worktrees/<KEY>/<repo>/`, on `ai/<KEY>` (the `worktree` skill), so
  tickets never share a checkout, a branch or a lock.
- **Claude Code settings.** Commit a project `.claude/settings.json` to this
  repo:
  - `permissions.deny` for `Read` of secrets files (`**/.env`, `**/*.pem`,
    `**/secrets*`) and for `glab mr merge` and `gh pr merge`;
  - the `git-guardrails-claude-code` hook, changed to allow `git push` to
    `ai/*` while still blocking `--force` (but not `--force-with-lease`),
    `reset --hard` and the others.

  These catch mistakes early; Layer 1 still decides.
- **Reset a ticket:**

  ```bash
  rm -r worktrees/<KEY> tickets/<KEY>
  ```

- **Reset everything:** delete `repos/`, `worktrees/`, `builds/` and `tickets/`, then
  run `/workspace sync`.

## Getting the kit onto the machine

If the machine is on a separate network, bring the kit across the way it is
already set up for. Run `python3 transfer/txtswap.py to-txt` (or
`transfer/pyswap.py to-py`) before the transfer, and the same script with
`back` after it (see `README.md`). Then clone the
target repos from the internal git host with `/workspace add`.

## Running the supervisor

Once the kit is on the machine, as the account that runs the factory:

1. At the kit's root, run `python3 -m factory setup`. It asks for the tools,
   the scope, the people whose comments count and a model each for the work
   and the review agent, writes `factory.toml` and checks it. Run it again to
   change an answer: it keeps every other setting and a copy of the file.
   Everything else goes into the file by hand:
   `factory/factory.trackers.example.toml` has the ticket, code, sandbox and
   monitor sections; each replaces the section of the same name in your copy.
   `[tickets]` and `[code]` each name their own tool, so any
   ticket tool goes with any code tool. `[tickets]` can be `jira`,
   `github` or `gitlab`; `[code]` can be `gitlab`, `github`, `bitbucket`
   (Data Center, with paths such as `PROJ/portal`) or `bitbucket-cloud` (paths
   such as `my-workspace/portal`, and no `url` needed). Neither Bitbucket has
   tickets here, so both need `[tickets]`. For Cloud, start from
   `factory/factory.bitbucket-cloud.example.toml`: the token in `BITBUCKET_TOKEN`
   is sent as a Bearer token, `[scope] people` takes your Bitbucket account's
   uuid (`GET https://api.bitbucket.org/2.0/user` shows it) while `user` stays
   your name in the ticket tool, and a reviewer's request for
   changes counts only if the token has admin rights on the repo, which
   Bitbucket wants before it says who can push. With another tool, leave `[tickets]` out to use the
   code tool's own issues: each repo in `[code.projects]` then holds its own
   tickets, issue 12 of `portal` is `portal-12`, and `projects` in `[scope]`
   lists repo names. To keep every ticket in one repo instead, set `issues`
   (`owner/repo`) and `project` (the key prefix, such as `GH`) in `[tickets]`.
   No ticket has to name its repos: a `Repo: portal, billing` line in its
   description says where to start, and its agent finds the rest.
   Check the setup with a dry run, which changes nothing:
   `python3 -B -m factory.supervisor reconcile`.
2. Put the tracker tokens in `~/.config/software-factory/env` as
   `NAME=value` lines (`chmod 600`). The units load it. The halt flag lives in
   the same directory.
3. `loginctl enable-linger $USER`, so the agents' services keep running
   after you log out and start again after a reboot.
   `python3 -m factory boot on` does this step and the next for the folder it runs in, and
   adds the board's service.
4. Copy the files in `factory/systemd/` to `~/.config/systemd/user/`,
   then `systemctl --user daemon-reload` and
   `systemctl --user enable --now factory-watch.service`. The timer
   (`factory-supervisor.timer`) passes once a minute without the quick looks, so
   news takes minutes; turn it off if you turned it on before
   (`systemctl --user disable --now factory-supervisor.timer`).
5. Watch an agent with `journalctl --user -u factory-agent@<KEY> -f`. Stop
   everything with `python3 -B -m factory.supervisor halt`.
6. See where everything stands with `python3 -B -m factory.board`. Type
   `<KEY> <message>` there to message a ticket's agent. Run it as the same user as
   the agents, so it can show each one's latest message. With `--serve` it opens
   a page in this machine's browser (over SSH it only prints the link), where
   you click a ticket to open it, message its agent, halt it or release it;
   it also lists what isn't set up right, as `python3 -B -m factory.check` does. From another
   machine, forward the port first (`ssh -L 8421:127.0.0.1:8421 <host>`). `--html` only
   keeps `state/supervisor/board.html` up to date, to look at, without the
   messages.
7. To track conversations you start yourself (the `track` skill), add this
   entry to `"hooks"` in `.claude/settings.json`, next to `"PreToolUse"`. Do it
   by hand: the proprietary guard stops an agent from editing that file.

   ```json
   "UserPromptSubmit": [
     {
       "hooks": [
         {
           "type": "command",
           "command": "cd \"$CLAUDE_PROJECT_DIR\" && python3 -B -m factory.hook",
           "timeout": 30
         }
       ]
     }
   ]
   ```

   Start those conversations from the kit's root, or the factory can't resume
   them and rebuilds from `STATE.md` instead.

The units expect the kit at `~/software-factory`; change
`WorkingDirectory` if it lives elsewhere.

**Without systemd,** such as on a Mac, skip steps 2 to 4. Set this in
`factory.toml`, leave `restart` out, and run `python3 -m factory` from the kit's
root (`stop` stops everything, `status` shows what runs, `update` moves it to the newest version):

```toml
[launcher]
start = ["python3", "-B", "-m", "factory.local", "start", "{key}"]
stop = ["python3", "-B", "-m", "factory.local", "stop", "{key}"]
```

`python3 -m factory boot on` starts all of it at login (`off` undoes that). A program
that starts at login doesn't see your shell's tokens, so put those that `gh` doesn't hold in
`~/.config/software-factory/env`, as in step 2.

A Mac that is asleep pauses the factory. While the supervisor runs, `factory.local`
keeps it from sleeping by itself; closing the lid still puts it to sleep.
Set the tokens in your shell first; for GitHub, being signed in to `gh` is enough.

**What the units protect (check).** The agent's unit can't gain privileges, and
sees the halt flag and the unit files read-only. That stops accidents, not a
determined process: it still runs as the same user and can talk to that
user's systemd. For a hard boundary, run the supervisor as another account.
Rootless Podman needs `newuidmap`, which `NoNewPrivileges` blocks: if agents use
`factory.sandbox` with it, remove `NoNewPrivileges` and `PrivateUsers` from the
agent's unit.

**What the agent may do.** Unattended runs use `--permission-mode dontAsk`, so
a tool that isn't in `--allowedTools` is refused instead of waiting for an
answer nobody gives. The example allows all of `Bash`, which is broad: Layer 1
is what prevents a merge. Narrow the list once you know what your repos need.

**Containers for builds.** `python3 -B -m factory.sandbox build <repo>` prepares
an image per repo from its CI image; `create`, `run` and `destroy` give each
ticket its own container with no network. Refresh the images with a timer.

## Future: several people on one machine (TODO, not done yet)

The layers above assume one person per machine. If several people share
the remote machine, change these before they start:

- **One machine account per person,** not one shared `factory` user.
  Otherwise everyone shares Claude Code and Codex settings, logins,
  transcripts (`~/.claude`, `~/.codex`) and the rate-limit log.
- **One clone per person,** in their own home, so `tickets/`, `worktrees/`
  and `state/` stay separate.
- **Shared build caches, not shared build trees.** Point everyone's
  `CCACHE_DIR` (or `SCCACHE_DIR`) at one group-writable folder, so builds
  reuse each other's object files. Keep the warm build trees per person
  (`worktree` skill), because a build tree has only one checked-out commit
  at a time.
- **Disk and CPU:** budget a build tree per person per slow repo, and cap
  parallel builds (`-j`) so one person's build doesn't starve the others.

**What each person's factory costs,** idle with its board and five waiting
agents, as `python3 -B -m factory.measure` found it on an 8-core Mac against a
made-up GitHub (not yet measured on the shared machine):

| Cost | Per person |
|---|---|
| CPU | about 1% of one core |
| Memory | about 160 MB, without the agents at work |
| GitHub requests | none counted while nothing changes; about 1,400 an hour with five busy tickets |

Set each person's `max_agents` to the cores divided by four times the number of
people, and at least 1: on 16 cores that is 2 for two people and 1 for four.
The four assumes an agent that builds or tests keeps about four cores busy,
which is not measured; raise it for large C++ builds. Each person's board takes
port 8421, or a free one when another has it, so use the link it prints.

## Checklist for when we have access

1. OS and version; do we have Docker or Podman, and can a non-root user use
   them?
2. Which CI image (or images) do the target repos build with, and can we pull
   it on the machine?
3. Can we create a dedicated `factory` user, and who administers the
   machine?
4. GitLab version and tier: protected branches, required approvals,
   push rules, project or group access tokens.
5. Jira: can we get a bot account, and with which permissions?
6. Network: which hosts can the machine reach (git host, Jira, API gateway,
   package mirror)? Is there a per-key quota on the API gateway?
7. Claude Code version on the machine: does it support `/sandbox`, hooks
   and `permissions.deny`?
8. Disk and CPU: how many worktrees and parallel builds fit, and is there
   room for a warm build tree and a compiler cache per repo (`worktree`
   skill, "Build while you edit")? C++ builds are large. Is `ccache` or
   `sccache` installed?
9. How files get on and off the machine, and who approves a transfer.

Once these are answered, write the actual setup here, replacing the
**(check)** marks, and add each repo's container image and setup steps to its
profile (the `repo-profile` skill, "Build: Needs").
