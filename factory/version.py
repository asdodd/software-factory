"""What git says about the kit itself: its version, and where it is hosted."""

import re
import subprocess
from pathlib import Path

KIT = Path(__file__).parent.parent
REMOTE = re.compile(r"(?:\w+://)?(?:[^@/]+@)?([^:/]+)(?::\d+)?[:/](?:scm/)?(.+?)(?:\.git)?/?")


def _git(kit: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(kit), *args], capture_output=True, text=True, check=True, timeout=10).stdout


def _has_own_repo(kit: Path) -> bool:
    return Path(_git(kit, "rev-parse", "--show-toplevel").strip()).resolve() == kit.resolve()


def hosted_at(kit: Path = KIT) -> tuple[str, str] | None:
    """(host, path) of the kit's origin, such as ("github.com", "org/kit")."""
    try:
        found = REMOTE.fullmatch(_git(kit, "remote", "get-url", "origin").strip()) if _has_own_repo(kit) else None
    except (OSError, subprocess.SubprocessError):
        return None
    return (found[1], found[2]) if found else None


def head(kit: Path = KIT) -> str:
    """The commit in the folder, or nothing when git can't say."""
    try:
        return _git(kit, "rev-parse", "HEAD").strip() if _has_own_repo(kit) else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def version(kit: Path = KIT) -> str:
    """The date and short ID of the commit it runs from."""
    try:
        if not _has_own_repo(kit):
            return "unknown"
        date, commit = _git(kit, "log", "-1", "--format=%cs %h").split()
        changed = ", edited" if _git(kit, "status", "--porcelain", "--untracked-files=no") else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unknown"
    return f"{date.replace('-', '.')} ({commit}{changed})"
