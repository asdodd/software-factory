"""Which version of the kit this is: the date and short ID of the commit it runs from."""

import subprocess
from pathlib import Path

KIT = Path(__file__).parent.parent


def _git(kit: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(kit), *args], capture_output=True, text=True, check=True, timeout=10).stdout


def version(kit: Path = KIT) -> str:
    try:
        if Path(_git(kit, "rev-parse", "--show-toplevel").strip()).resolve() != kit.resolve():
            return "unknown"
        date, commit = _git(kit, "log", "-1", "--format=%cs %h").split()
        edited = ", edited" if _git(kit, "status", "--porcelain", "--untracked-files=no") else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unknown"
    return f"{date.replace('-', '.')} ({commit}{edited})"
