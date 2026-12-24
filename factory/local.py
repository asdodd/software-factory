"""Run the factory on a machine without systemd, such as a Mac.

    python3 -B -m factory.local up                    # start the supervisor, the board and the agents
    python3 -B -m factory.local down                  # stop them all; tickets stay claimed
    python3 -B -m factory.local status
    python3 -B -m factory.local supervisor claim KEY  # any supervisor command, with the tokens it needs

`start KEY` and `stop KEY` are for [launcher] in factory.toml. Each program's log and
process ID are in state/supervisor/local/. A missing GitHub token comes from `gh`. Agents get
neither tokens nor the settings of a Claude Code session that started them. While the
supervisor runs, a Mac doesn't go to sleep by itself, but closing its lid still pauses everything.
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

from factory.agent import DEFAULT_AGENT
from factory.config import load_config
from factory.store import local_dir, tracked
from factory.tracker import KEY
from factory.version import KIT

KEPT = ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "TMPDIR", "SSH_AUTH_SOCK")
PASS_SECONDS = 60
STOP_SECONDS = 30
AGENT = "agent-"
STAY_AWAKE = "caffeinate"
OURS = ("factory.", f"{STAY_AWAKE} -i -w")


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
        shown = subprocess.run(["ps", "-o", "stat=,command=", "-p", str(pid)], capture_output=True, text=True).stdout
        return pid if any(mark in shown for mark in OURS) and not shown.startswith("Z") else 0

    def _command(self, module: str, *args: str) -> list[str]:
        return [sys.executable, "-B", "-m", f"factory.{module}", "--config", self.config, *args]

    def _spawn(self, name: str, command: list[str], env: dict[str, str]) -> None:
        if self.pid(name):
            return
        with open(self.home / f"{name}.log", "a") as log:
            started = subprocess.Popen(command, cwd=KIT, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                       start_new_session=True)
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
        """What the supervisor and the board need to reach the ticket and code tools."""
        sections = [self.cfg.get(name, {}) for name in ("tickets", "code")]
        names = {section["token_env"] for section in sections if "token_env" in section}
        names |= {"JIRA_TOKEN", "GITLAB_TOKEN", "GITHUB_TOKEN", "BITBUCKET_TOKEN"}
        found = {name: os.environ[name] for name in names if name in os.environ}
        needed = next((s.get("token_env", "GITHUB_TOKEN") for s in sections if s.get("kind") == "github"), "")
        if needed and needed not in found and shutil.which("gh"):
            said = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
            if said.returncode == 0:
                found[needed] = said.stdout.strip()
        return found

    def start(self, key: str) -> None:
        self._spawn(AGENT + key, self._command("agent", key), clean())

    def stop(self, key: str) -> None:
        self._end(AGENT + key, {**DEFAULT_AGENT, **self.cfg.get("agent", {})}["checkpoint_seconds"] + STOP_SECONDS)

    def agents(self) -> list[str]:
        return [path.stem.removeprefix(AGENT) for path in sorted(self.home.glob(f"{AGENT}*.pid"))]

    def up(self) -> None:
        env = {**clean(), **self.tokens()}
        self._spawn("supervisor", self._command("local", "passes"), env)
        if shutil.which(STAY_AWAKE):
            self._spawn(STAY_AWAKE, [STAY_AWAKE, "-i", "-w", str(self.pid("supervisor"))], clean())
        self._spawn("board", self._command("board", "--serve"), env)
        for key in tracked(KIT / self.state):
            self.start(key)

    def down(self) -> None:
        for name in ("supervisor", STAY_AWAKE, "board"):
            self._end(name, STOP_SECONDS)
        for key in self.agents():
            self.stop(key)

    def passes(self) -> None:
        while True:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), flush=True)
            self.supervisor(["reconcile", "--apply"], dict(os.environ))
            time.sleep(PASS_SECONDS)

    def supervisor(self, args: list[str], env: dict[str, str]) -> int:
        return subprocess.run(self._command("supervisor", *args), cwd=KIT, env=env).returncode

    def status(self) -> str:
        names = ("supervisor", "board", *(AGENT + key for key in self.agents()))
        return "\n".join(f"{name}: {'running' if self.pid(name) else 'not running'}" for name in names)


def clean() -> dict[str, str]:
    return {name: os.environ[name] for name in KEPT if name in os.environ}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the factory without systemd.")
    parser.add_argument("--config", default="factory.toml")
    parser.add_argument("what", choices=("up", "down", "status", "start", "stop", "supervisor", "passes"))
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    local = Local(args.config)
    if args.what in ("start", "stop"):
        if len(args.rest) != 1 or not KEY.fullmatch(args.rest[0]):
            raise SystemExit(f"{args.what} needs one ticket")
        getattr(local, args.what)(args.rest[0])
    elif args.what == "supervisor":
        return local.supervisor(args.rest, {**os.environ, **local.tokens()})
    elif args.what == "status":
        print(local.status())
    else:
        getattr(local, args.what)()
    return 0


if __name__ == "__main__":
    sys.exit(main())
