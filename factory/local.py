"""Run the factory on this machine, from this folder. It needs no systemd, so it works on a Mac.

    python3 -m factory            # start it, or open its board when it runs already
    python3 -m factory stop       # stop it all; tickets stay claimed
    python3 -m factory status
    python3 -m factory update     # stop it, get the newest version, start it again
    python3 -m factory attach KEY  (opens a ticket's agent in this terminal)
    python3 -m factory boot on     (starts it with this computer; off undoes it)
    python3 -m factory try        (a practice board with made-up tickets and a tour)
    python3 -m factory setup      (asks for the settings, writes factory.toml and checks it)
    python3 -m factory supervisor claim KEY   # any supervisor command, with the tokens it needs

`start KEY` and `stop KEY`, for one ticket's agent, are for [launcher] in factory.toml. Each
program's log and process ID are in state/supervisor/local/. A missing GitHub token comes from
`gh`. Agents get neither tokens nor the settings of a Claude Code session that started them; their
factory.tool reaches the ticket and code tools through the supervisor (factory/go_between.py).
While the supervisor runs, a Mac doesn't go to sleep by itself, but closing its lid still
pauses everything.
"""

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib
import webbrowser
from contextlib import suppress
from pathlib import Path

from factory import attach, board_sim, boot, loop, repo_import, services, setup, supervisor
from factory.agent import DEFAULT_AGENT
from factory.config import load_config
from factory.store import local_dir, tracked
from factory.tracker import KEY
from factory.version import KIT

KEPT = ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "TMPDIR", "SSH_AUTH_SOCK")
STOP_SECONDS = 30
AGENT = "agent-"
STAY_AWAKE = "caffeinate"
LINK = re.compile(r"^Open (http\S+)$", re.MULTILINE)
LINK_SECONDS = 15


class Local:
    def __init__(self, config: str | Path):
        self.config = str(Path(config).resolve())
        self.cfg = load_config(config)
        self.state = Path(self.cfg["supervisor"]["state_dir"])
        self.home = local_dir(KIT / self.state)
        self.home.mkdir(parents=True, exist_ok=True)

    def pid(self, name: str) -> int:
        """The running program that was started under this name, or 0."""
        try:
            pid = int((self.home / f"{name}.pid").read_text())
        except (FileNotFoundError, ValueError):
            return 0
        shown = subprocess.run(
            ["ps", "-ww", "-o", "stat=,command=", "-p", str(pid)], capture_output=True, text=True
        ).stdout
        ours = (f"--config {self.config} ", f"{STAY_AWAKE} -i -w")
        return pid if any(mark in f"{shown.strip()} " for mark in ours) and not shown.startswith("Z") else 0

    def _command(self, module: str, *args: str) -> list[str]:
        return [sys.executable, "-B", "-m", f"factory.{module}", "--config", self.config, *args]

    def _spawn(self, name: str, command: list[str], env: dict[str, str]) -> None:
        if self.pid(name):
            return
        with open(self.home / f"{name}.log", "a") as log:
            started = subprocess.Popen(
                command, cwd=KIT, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
            )
        (self.home / f"{name}.pid").write_text(str(started.pid))

    def _end(self, name: str, seconds: float) -> None:
        pid = self.pid(name)
        if pid:
            os.kill(pid, signal.SIGTERM)
            until = time.time() + seconds
            while self.pid(name) and time.time() < until:
                time.sleep(0.1)
            if self.pid(name):
                os.killpg(pid, signal.SIGKILL)
            with suppress(ChildProcessError):
                os.waitpid(pid, 0)
        (self.home / f"{name}.pid").unlink(missing_ok=True)

    def tokens(self) -> dict[str, str]:
        return services.tokens(self.cfg, setup.env_file())

    def start(self, key: str) -> None:
        self._spawn(AGENT + key, self._command("agent", key), clean())

    def stop(self, key: str) -> None:
        self._end(AGENT + key, {**DEFAULT_AGENT, **self.cfg.get("agent", {})}["checkpoint_seconds"] + STOP_SECONDS)

    def agents(self) -> list[str]:
        return [path.stem.removeprefix(AGENT) for path in sorted(self.home.glob(f"{AGENT}*.pid"))]

    def up(self) -> str:
        """Start what isn't running, and return the board's link."""
        if "factory.local" not in self.cfg.get("launcher", {}).get("start", []):
            raise SystemExit(
                "[launcher] in factory.toml starts agents another way. Set it as "
                'docs/isolated-environment.md says under "Without systemd".'
            )
        shown, log = self.pid("board"), self.home / "board.log"
        old = 0 if shown or not log.exists() else log.stat().st_size
        env = {**clean(), **self.tokens()}
        self._spawn("supervisor", self._command("local", "passes"), env)
        if shutil.which(STAY_AWAKE):
            self._spawn(STAY_AWAKE, [STAY_AWAKE, "-i", "-w", str(self.pid("supervisor"))], clean())
        self._spawn("board", self._command("board", "--serve"), env)
        for key in tracked(KIT / self.state):
            self.start(key)
        link, until = self._link(old), time.time() + LINK_SECONDS
        while not link and self.pid("board") and time.time() < until:
            time.sleep(0.1)
            link = self._link(old)
        if shown and link:
            webbrowser.open(link)
        return link

    def _link(self, after: int) -> str:
        with open(self.home / "board.log", "rb") as log:
            log.seek(after)
            return (LINK.findall(log.read().decode(errors="replace")) or [""])[-1]

    def down(self) -> None:
        for name in ("supervisor", STAY_AWAKE, "board"):
            self._end(name, STOP_SECONDS)
        for key in self.agents():
            self.stop(key)

    def update(self) -> None:
        """Stop, pull, and start again as a new process, so that it runs the new files."""
        if _git("status", "--porcelain", "--untracked-files=no") or _git("branch", "--show-current") != "main":
            raise SystemExit(
                "This folder has edits or isn't on main, so nothing was updated. "
                "Changes to the kit belong in a worktree."
            )
        self.down()
        pulled = subprocess.run(["git", "pull", "--ff-only"], cwd=KIT).returncode
        started = subprocess.run(self._command("local", "start"), cwd=KIT).returncode
        if pulled:
            raise SystemExit("The newest version could not be pulled, so the one before it runs again.")
        if started:
            raise SystemExit(started)

    def passes(self) -> None:
        loop.run(self.config)

    def supervisor(self, args: list[str], env: dict[str, str]) -> int:
        return subprocess.run(self._command("supervisor", *args), cwd=KIT, env=env).returncode

    def status(self) -> str:
        names = ("supervisor", "board", *(AGENT + key for key in self.agents()))
        return "\n".join(f"{name}: {'running' if self.pid(name) else 'not running'}" for name in names)


def clean() -> dict[str, str]:
    return {name: os.environ[name] for name in KEPT if name in os.environ}


def env_with(local: Local) -> dict[str, str]:
    return {**os.environ, **local.tokens()}


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=KIT, capture_output=True, text=True, check=True).stdout.strip()


WORDS = {
    "start": "[KEY]\n\nStart the factory, or open its board when it runs already. With KEY, start that ticket's agent.",
    "stop": "[KEY]\n\nStop the whole factory, or only that ticket's agent. Tickets stay claimed.",
    "status": "\n\nSay what runs.",
    "update": "\n\nStop the factory, get the newest version and start it again.",
    "attach": "KEY\n\nOpen that ticket's own conversation in this terminal. When you leave it, the factory can go on.",
    "boot": "on|off|status\n\nStart the factory by itself when this computer starts and you sign in.",
    "import": "GROUP [--branch-only NAMES] [--skip NAMES]\n\nAdd every repo of a group, or of a repo with submodules.",
    "try": "\n\nOpen a practice board with made-up tickets and a tour. It needs no settings and touches nothing real.",
    "passes": "\n\nThe supervisor's loop. start runs it; there is no need to run it yourself.",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m factory", description="Set up, start, stop or update the factory."
    )
    parser.add_argument("--config", default="factory.toml")
    parser.add_argument("what", nargs="?", default="start", choices=(*WORDS, "supervisor", "setup"))
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.what == "setup":
        return setup.main(["--config", args.config, *args.rest])
    if {"-h", "--help"} & set(args.rest):
        if args.what == "supervisor":
            return supervisor.main(args.rest)
        print(f"usage: python3 -m factory {args.what} {WORDS[args.what]}")
        return 0
    if args.what == "try":
        return board_sim.main(["--tour", *args.rest])
    if not Path(args.config).exists():
        raise SystemExit(
            f"There is no {args.config} yet. Make one with: python3 -m factory setup\n"
            "New here? This opens a practice board with a tour: python3 -m factory try"
        )
    try:
        local = Local(args.config)
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{args.config} can't be read: {e}") from e
    if args.what == "supervisor":
        return local.supervisor(args.rest, env_with(local))
    if args.what == "import":
        os.environ.update(local.tokens())
        return repo_import.main(args.rest, args.config)
    if args.what == "boot":
        print(boot.main(args.rest, local.config, local.cfg))
        return 0
    if args.what == "attach":
        if len(args.rest) != 1 or not KEY.fullmatch(args.rest[0]):
            raise SystemExit("attach takes one ticket")
        return attach.attach(args.rest[0], local.cfg, lambda *words: local.supervisor([*words], env_with(local)))
    if args.what in ("start", "stop") and args.rest:
        if len(args.rest) != 1 or not KEY.fullmatch(args.rest[0]):
            raise SystemExit(f"{args.what} takes one ticket, or nothing for the whole factory")
        getattr(local, args.what)(args.rest[0])
    elif args.what == "start":
        link = local.up()
        print(
            f"The factory runs. Its board: {link}"
            if link
            else f"The board didn't start: see {local.home / 'board.log'}"
        )
        return 0 if link else 1
    elif args.what == "stop":
        print("Stopping. An agent at work first writes down where it is, which can take two minutes.", flush=True)
        local.down()
        print("The factory is stopped. Its tickets stay claimed.")
    elif args.what == "status":
        print(local.status())
    else:
        getattr(local, args.what)()
    return 0


if __name__ == "__main__":
    sys.exit(main())
