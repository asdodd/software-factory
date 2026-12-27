"""Whether a pushed branch conflicts with its repo's default branch, for one that has no MR to ask about.

It fetches both into a bare repo of the factory's own, which borrows the clone's
objects to stay small. Git never runs inside the clone: an agent works there, and
could have changed its settings, or hold its locks.
"""

import os
import subprocess
from pathlib import Path

from factory.tracker import ServiceError

GIT_SECONDS = 60
TARGET = "refs/heads/target"


def git(*args: str | Path, seconds: int = GIT_SECONDS) -> subprocess.CompletedProcess[str]:
    """Run git without the caller's git settings, and without ever asking a person anything."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", *map(str, args)],
        capture_output=True,
        text=True,
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=seconds,
        env={**env, "GIT_TERMINAL_PROMPT": "0"},
    )


def _shared(clone: Path) -> Path:
    """The folder with the clone's settings and objects, which a worktree shares with the clone it was made from."""
    dot = clone / ".git"
    if not dot.is_file():
        return dot
    own = clone / dot.read_text().removeprefix("gitdir:").strip()
    common = own / "commondir"
    return own / common.read_text().strip() if common.is_file() else own


def origin(clone: Path) -> str:
    """Where a clone comes from, read from its settings without using them."""
    return git("config", "--file", _shared(clone) / "config", "remote.origin.url").stdout.strip()


def conflict(home: Path, clone: Path, branch: str, target: str = "") -> bool | None:
    """None when the repo isn't cloned here. `home` is where the factory's own copy goes. No `target` is the default
    branch."""
    objects = _shared(clone) / "objects"
    if not objects.is_dir():
        return None
    ours, theirs = f"refs/heads/{branch}", f"refs/heads/{target}" if target else "HEAD"
    try:
        url = origin(clone)
        if not (home / "HEAD").exists():
            git("init", "-q", "--bare", home).check_returncode()
        (home / "objects" / "info" / "alternates").write_text(f"{objects.resolve()}\n")
        git(
            "-C", home, "fetch", "-q", "--no-tags", "--", url, f"+{theirs}:{TARGET}", f"+{ours}:{ours}"
        ).check_returncode()
        merged = git("-C", home, "merge-tree", "--write-tree", TARGET, ours)
        if merged.returncode != 1:
            merged.check_returncode()
    except (OSError, subprocess.SubprocessError) as e:
        raise ServiceError(f"Git could not check {clone.name} {branch} for conflicts", type(e).__name__) from None
    return merged.returncode == 1
