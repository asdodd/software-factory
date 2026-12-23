"""The copy of the kit the factory runs from, apart from the one a person works in.

    python3 -B -m factory.install [FOLDER] [--ref REF]     # default: ~/software-factory, the newest main

Run it from your own checkout. The first time it clones the kit there, with your
factory.toml and the repos you have cloned. After that it moves the copy to the
newest version, while no agent is at work. The supervisor, the board and every agent run from
that folder, so nothing you do in your own checkout reaches them.
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from factory.config import load_config
from factory.driver import awake
from factory.mirror import git, origin
from factory.store import tracked
from factory.version import KIT, PINNED, edited, pinned, version

FOLDER = "~/software-factory"
CLONE_SECONDS = 600


def _busy(home: Path) -> list[str]:
    """The tickets whose agents are at work in this copy."""
    settings = home / "factory.toml"
    if not settings.exists():
        return []
    state = home / load_config(settings)["supervisor"]["state_dir"]
    return [key for key in tracked(state) if awake(state, key)]


def _create(kit: Path, home: Path) -> None:
    git("clone", "-q", "--no-checkout", origin(kit), home, seconds=CLONE_SECONDS).check_returncode()
    git("-C", home, "config", PINNED, "true").check_returncode()
    if (kit / "factory.toml").exists():
        shutil.copy2(kit / "factory.toml", home / "factory.toml")
    for source in sorted((kit / "repos").glob("*/.git")):
        clone = home / "repos" / source.parent.name
        git("clone", "-q", origin(source.parent), clone, seconds=CLONE_SECONDS).check_returncode()


def install(kit: Path, home: Path, ref: str) -> str:
    if home.exists():
        if not pinned(home):
            raise SystemExit(f"{home} exists and isn't the factory's own copy, so it is left alone")
        if edited(home):
            raise SystemExit(f"{home} has edited files: look at them with git status, and undo them first")
        busy = _busy(home)
        if busy:
            raise SystemExit(f"{', '.join(busy)} is running there: stop the factory first")
        git("-C", home, "fetch", "-q", "--tags", "origin", seconds=CLONE_SECONDS).check_returncode()
    else:
        _create(kit, home)
    git("-C", home, "checkout", "-q", "--detach", ref).check_returncode()
    return version(home)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make or update the copy of the kit that the factory runs from.")
    parser.add_argument("folder", nargs="?", default=FOLDER)
    parser.add_argument("--ref", default="origin/main")
    args = parser.parse_args(argv)
    home = Path(args.folder).expanduser().resolve()
    try:
        print(f"{home} is at {install(KIT, home, args.ref)}")
    except subprocess.SubprocessError as e:
        raise SystemExit(f"git failed: {str(getattr(e, 'stderr', '') or e).strip()}") from None
    return 0


if __name__ == "__main__":
    sys.exit(main())
