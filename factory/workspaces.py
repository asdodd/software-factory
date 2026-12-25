"""A ticket's own clone of a repo: worktrees/<KEY>/<name>, on branch ai/<KEY>.

    python3 -B -m factory.workspaces <KEY> <name>...

Each has its own branches, settings and locks, so tickets can't get in each
other's way. Its files come from repos/<name> as hard links, so it takes little
disk. The runner makes them before each run; the command adds one partway.
"""

import argparse
import shutil
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

from factory.mirror import git, origin
from factory.tracker import ServiceError
from factory.version import KIT, hosted_at

CLONE_SECONDS = 600


def source_of(root: Path, name: str) -> Path | None:
    """The checkout to clone: the one in repos/, or this kit when it goes by that name."""
    cloned = root / "repos" / name
    if (cloned / ".git").is_dir():
        return cloned
    home = hosted_at(root)
    return root if home and home[1].rsplit("/", 1)[-1] == name else None


def _clone(source: Path, into: Path, branch: str) -> None:
    git("clone", "-q", "--no-checkout", source, into, seconds=CLONE_SECONDS).check_returncode()
    git("-C", into, "remote", "set-url", "origin", origin(source)).check_returncode()
    git("-C", into, "fetch", "-q", "--prune", "origin", seconds=CLONE_SECONDS).check_returncode()
    git("-C", into, "remote", "set-head", "origin", "--auto").check_returncode()
    pushed = git("-C", into, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}").returncode == 0
    start = ["--track", f"origin/{branch}"] if pushed else ["--no-track", "origin/HEAD"]
    git("-C", into, "checkout", "-q", "-B", branch, *start, seconds=CLONE_SECONDS).check_returncode()


def make(root: Path, key: str, names: Iterable[str]) -> list[Path]:
    """The clones that were missing and now exist. A repo that isn't in repos/ yet is left for the agent to add."""
    made = []
    for name in names:
        home = root / "worktrees" / key / name
        source = None if home.exists() else source_of(root, name)
        if source is None:
            continue
        home.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=home.parent, prefix=f".{name}-") as folder:
            try:
                _clone(source, Path(folder) / name, f"ai/{key}")
            except (OSError, ValueError) as e:
                raise ServiceError(f"{name} could not be cloned for {key}", type(e).__name__) from None
            except Exception as e:
                said = str(getattr(e, "stderr", "") or "").strip().splitlines()
                raise ServiceError(f"{name} could not be cloned for {key}", said[-1] if said else "") from None
            shutil.move(Path(folder) / name, home)
        made.append(home)
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Give a ticket its own clones.")
    parser.add_argument("key")
    parser.add_argument("names", nargs="+")
    args = parser.parse_args(argv)
    try:
        make(KIT, args.key, args.names)
    except ServiceError as e:
        raise SystemExit(str(e)) from None
    missing = [name for name in args.names if not (KIT / "worktrees" / args.key / name).is_dir()]
    if missing:
        raise SystemExit(f"Clone {', '.join(missing)} into repos/ first (the workspace skill), then run this again")
    print("\n".join(f"worktrees/{args.key}/{name}" for name in args.names))
    return 0


if __name__ == "__main__":
    sys.exit(main())
