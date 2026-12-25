"""Start the factory by itself with this computer: a login item on a Mac, user services with systemd.

It writes no token. What starts by itself doesn't read your shell's settings, so a token comes from `gh`
or from ~/.config/software-factory/env.
"""

import getpass
import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from factory.version import KIT

UNITS = KIT / "factory" / "systemd"
STARTED = ("factory-watch.service", "factory-board.service")
COPIED = (*STARTED, "factory-agent@.service")


def _run(*command: str) -> None:
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{' '.join(command)} failed: {(done.stderr or done.stdout).strip()}")


class LoginItem:
    """A Mac's own way to start something at login. It is read at the next login, so nothing starts or stops now."""

    def __init__(self, config: str):
        name = f"software-factory.{hashlib.sha256(config.encode()).hexdigest()[:8]}"
        self.config, self.name = config, name
        self.path = Path.home() / "Library" / "LaunchAgents" / f"{name}.plist"

    def on(self) -> str:
        log = str(Path.home() / "Library" / "Logs" / f"{self.name}.log")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(
            plistlib.dumps({
                "Label": self.name,
                "ProgramArguments": [sys.executable, "-B", "-m", "factory", "--config", self.config, "start"],
                "WorkingDirectory": str(KIT),
                "EnvironmentVariables": {"PATH": os.environ["PATH"]},
                "RunAtLoad": True,
                "AbandonProcessGroup": True,
                "StandardOutPath": log,
                "StandardErrorPath": log,
            })
        )
        return "The factory starts by itself the next time you sign in to this Mac."

    def off(self) -> str:
        self.path.unlink(missing_ok=True)
        return "The factory no longer starts by itself."

    def is_on(self) -> bool:
        return self.path.exists()


class Services:
    """systemd user services. Each ticket's agent already has one, which the supervisor turns on and off."""

    def __init__(self) -> None:
        self.folder = Path.home() / ".config" / "systemd" / "user"

    def on(self) -> str:
        self.folder.mkdir(parents=True, exist_ok=True)
        for name in COPIED:
            text = (UNITS / name).read_text().replace("WorkingDirectory=%h/software-factory", f"WorkingDirectory={KIT}")
            path = os.environ["PATH"].replace("%", "%%")
            (self.folder / name).write_text(text.replace("[Service]\n", f'[Service]\nEnvironment="PATH={path}"\n', 1))
        _run("systemctl", "--user", "daemon-reload")
        _run("systemctl", "--user", "enable", *STARTED)
        _run("loginctl", "enable-linger", getpass.getuser())
        return (
            "The factory starts by itself with this computer. To start it now: "
            f"systemctl --user start {' '.join(STARTED)}\n"
            "The board's link: journalctl --user -u factory-board"
        )

    def off(self) -> str:
        _run("systemctl", "--user", "disable", *STARTED)
        return "The factory no longer starts by itself. The agents of claimed tickets still do."

    def is_on(self) -> bool:
        return not subprocess.run(["systemctl", "--user", "is-enabled", *STARTED], capture_output=True).returncode


def main(args: list[str], config: str, cfg: dict) -> str:
    if args not in (["on"], ["off"], ["status"]):
        raise SystemExit("boot takes on, off or status")
    item: LoginItem | Services
    if cfg.get("launcher", {}).get("start", [""])[0] == "systemctl":
        item = Services()
    elif sys.platform == "darwin":
        item = LoginItem(config)
    elif shutil.which("systemctl"):
        raise SystemExit("On this computer systemd does that. Run: python3 -m factory setup --launcher systemd")
    else:
        raise SystemExit("This computer has neither systemd nor a Mac's login items. Add `python3 -m factory` to cron.")
    if args == ["status"]:
        return "on" if item.is_on() else "off"
    return item.on() if args == ["on"] else item.off()
