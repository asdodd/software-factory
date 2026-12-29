"""A ticket's own clone of a repo: worktrees/<KEY>/<name>, on branch ai/<KEY>.

    python3 -B -m factory.workspaces <KEY> <name>...

Each has its own branches, settings and locks, so tickets can't get in each
other's way. Its files come from repos/<name> as hard links, so it takes little
disk. The runner makes them before each run; the command adds one partway.
"""

import argparse
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from factory import services
from factory.config import load_config
from factory.mirror import git, origin, shared
from factory.store import read_record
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


def _clone(source: Path, into: Path, branch: str, target: str = "") -> None:
    git("clone", "-q", "--no-checkout", source, into, seconds=CLONE_SECONDS).check_returncode()
    git("-C", into, "remote", "set-url", "origin", origin(source)).check_returncode()
    git("-C", into, "fetch", "-q", "--prune", "origin", seconds=CLONE_SECONDS).check_returncode()
    git("-C", into, "remote", "set-head", "origin", target or "--auto").check_returncode()
    pushed = git("-C", into, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}").returncode == 0
    start = ["--track", f"origin/{branch}"] if pushed else ["--no-track", "origin/HEAD"]
    git("-C", into, "checkout", "-q", "-B", branch, *start, seconds=CLONE_SECONDS).check_returncode()


def make(root: Path, key: str, names: Iterable[str], targets: Mapping[str, str] | None = None) -> list[Path]:
    """The clones that were missing and now exist. A repo that isn't in repos/ yet is left for the agent to add.

    In a clone of a repo with a target branch, origin/HEAD is that branch, so whatever compares with it is right.
    """
    made = []
    for name in names:
        home = root / "worktrees" / key / name
        source = None if home.exists() else source_of(root, name)
        if source is None:
            continue
        home.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=home.parent, prefix=f".{name}-") as folder:
            try:
                _clone(source, Path(folder) / name, f"ai/{key}", (targets or {}).get(name, ""))
            except (OSError, ValueError) as e:
                raise ServiceError(f"{name} could not be cloned for {key}", type(e).__name__) from None
            except Exception as e:
                said = str(getattr(e, "stderr", "") or "").strip().splitlines()
                raise ServiceError(f"{name} could not be cloned for {key}", said[-1] if said else "") from None
            shutil.move(Path(folder) / name, home)
        made.append(home)
    return made


def _output(*args: str | Path) -> str:
    done = git(*args)
    done.check_returncode()
    return done.stdout


def _digest(path: Path) -> str:
    if path.is_symlink():
        return f"a link to {os.readlink(path)}"
    if path.is_file():
        with path.open("rb") as f:
            content = hashlib.file_digest(f, "sha256").hexdigest()[:12]
        return f"with content {content} and mode {path.stat().st_mode & 0o777:o}"
    return "a folder" if path.is_dir() else "deleted"


def _worktrees(repo: Path, label: str) -> dict[str, str]:
    listed = (shared(repo) / "worktrees").glob("*/gitdir")
    return {f"{label} {Path(entry.read_text().strip()).parent}": "listed" for entry in listed}


def _facts(clone: Path) -> dict[str, str]:
    """Git reads the clone's files and index from a bare repo made here, so the clone's settings aren't used."""
    dot = clone / ".git"
    if dot.is_symlink() or not dot.is_dir():
        raise ValueError(f"{dot} is not a folder")
    facts = _worktrees(clone, "worktree")
    for line in _output("ls-remote", "--symref", "--", clone).splitlines():
        value, ref = line.split("\t", 1)
        if ref == "HEAD":
            item = "branch checked out" if value.startswith("ref: ") else "commit checked out"
            facts[item] = value.removeprefix("ref: refs/heads/")
        elif ref.startswith("refs/heads/"):
            facts[f"branch {ref.removeprefix('refs/heads/')}"] = value
    with tempfile.TemporaryDirectory() as bare:
        _output("init", "-q", "--bare", bare)
        for name in ("index", "info/exclude", *(shared.name for shared in dot.glob("sharedindex.*"))):
            if (dot / name).is_file():
                (Path(bare) / name).parent.mkdir(exist_ok=True)
                shutil.copy2(dot / name, Path(bare) / name)
        tree = ("--git-dir", bare, "--work-tree", clone, "-c", "core.bare=false", "-C", clone)
        for entry in filter(None, _output(*tree, "ls-files", "-s", "-z").split("\0")):
            staged, path = entry.split("\t", 1)
            facts[f"staged {path}"] = staged
        changed = _output(*tree, "ls-files", "-z", "-m", "-d", "-o", "--exclude-standard")
        for path in filter(None, changed.split("\0")):
            facts[f"changed or untracked file {path}"] = _digest(clone / path)
    return facts


def clones(root: Path, key: str) -> list[Path]:
    """The ticket's clones, by their full paths."""
    return [clone for clone in sorted((root.absolute() / "worktrees" / key).glob("*")) if (clone / ".git").exists()]


def review_note(root: Path, key: str, targets: Mapping[str, str | Sequence[str]], named: Sequence[str] = ()) -> str:
    """The clones a review reads, and the command that reads each one's diff."""
    lines = []
    for clone in clones(root, key):
        head = git("-C", clone, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").stdout.strip()
        listed = services.picked(targets, named).get(clone.name)
        for at, target in enumerate([f"origin/{one}" for one in listed] if listed else [head or "origin/HEAD"]):
            tip = f"origin/{services.own_branch(key, at)}" if at else "HEAD"
            lines.append(
                f"The clone of {clone.name} is {clone} and its target branch is {target.removeprefix('origin/')}: "
                f"`git -C {shlex.quote(str(clone))} diff {target}...{tip}`"
            )
    return "\n".join(lines)


def snapshot(root: Path, key: str) -> dict[str, dict[str, str]]:
    """What a review must leave alone, for each of the ticket's clones. Ignored files are left out.

    The worktrees of the checkout a clone came from count too, since a review can add one there.
    """
    folder = root / "worktrees" / key
    found = {}
    for clone in sorted(folder.iterdir()) if folder.is_dir() else []:
        if clone.name.startswith("."):
            continue
        name = clone.relative_to(root).as_posix()
        try:
            source = source_of(root, clone.name)
            found[name] = _facts(clone) | (_worktrees(source, f"worktree of {source}:") if source else {})
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            found[name] = {"git": f"unreadable ({type(e).__name__})"}
    return found


def changes(before: dict[str, dict[str, str]], after: dict[str, dict[str, str]]) -> list[str]:
    """One line for each thing that differs between two snapshots."""
    found = []
    for name in sorted(before.keys() | after.keys()):
        if name not in before or name not in after:
            found.append(f"{name}: the folder is {'new' if name in after else 'gone'}")
            continue
        old, new = before[name], after[name]
        if "git" in new:
            found.append(f"{name}: could not be compared, because git there is {new['git']}")
            continue
        for item in sorted(old.keys() | new.keys()):
            if old.get(item) != new.get(item):
                found.append(f"{name}: {item}: was {old.get(item, 'not there')}, now {new.get(item, 'not there')}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Give a ticket its own clones.")
    parser.add_argument("key")
    parser.add_argument("names", nargs="+")
    args = parser.parse_args(argv)
    try:
        config, into = KIT / "factory.toml", None
        if config.is_file():
            cfg = load_config(config)
            named = read_record(cfg["supervisor"]["state_dir"], args.key).get("branches", [])
            into = services.usual(services.target_lists(cfg), named)
        make(KIT, args.key, args.names, into)
    except (OSError, ValueError, TypeError, ServiceError) as e:
        raise SystemExit(str(e)) from None
    missing = [name for name in args.names if not (KIT / "worktrees" / args.key / name).is_dir()]
    if missing:
        raise SystemExit(f"Clone {', '.join(missing)} into repos/ first (the workspace skill), then run this again")
    print("\n".join(f"worktrees/{args.key}/{name}" for name in args.names))
    return 0


if __name__ == "__main__":
    sys.exit(main())
