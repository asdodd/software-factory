"""What a repo needs before the factory works on it, and the ticket that has an agent add it.

    python3 -B -m factory.onboard                   # every repo in [scope]
    python3 -B -m factory.onboard portal            # one of them
    python3 -B -m factory.onboard portal --path .   # as committed in this clone, such as a ticket's
    python3 -B -m factory.onboard portal --ticket   # the setup ticket's text

It reads file names only, so it can run before the guard has checked the repo. It exits with 1 when a repo
isn't ready.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from factory import profiles, repo_score, services
from factory.config import load_config
from factory.lessons import kit_name
from factory.mirror import git, origin
from factory.tracker import Scope
from factory.version import KIT
from factory.workspaces import source_of

FETCH_SECONDS = 20
PATTERNS = {one.name: one.pattern for one in repo_score.CRITERIA}


@dataclass(frozen=True)
class Part:
    """`setup` says whether the setup ticket adds it. The rest takes a ticket of its own."""

    name: str
    pattern: str
    why: str
    setup: bool


PARTS = (
    Part("Profile", rf"^{re.escape(profiles.IN_REPO)}$", "how to build, test, check and ship the repo", True),
    Part("Agent instructions", PATTERNS["agent instructions"], "an AGENTS.md that points to the profile", True),
    Part("Tests", PATTERNS["tests"], "without them no agent can show that a change works", False),
    Part("CI", PATTERNS["CI"], "it runs the tests on every MR, and wakes the agent when they fail", False),
)


@dataclass(frozen=True)
class Repo:
    """`missing` is None when nobody could look, because the repo isn't cloned here."""

    name: str
    branch_only: bool
    missing: tuple[Part, ...] | None

    @property
    def to_set_up(self) -> list[Part]:
        return [part for part in self.missing or () if part.setup]

    @property
    def ready(self) -> bool:
        return self.missing is not None and not self.to_set_up


def _names(clone: Path, ref: str) -> list[str] | None:
    listed = git("-C", clone, "ls-tree", "-r", "--name-only", "-z", ref)
    return None if listed.returncode else [name for name in listed.stdout.split("\0") if name]


def newest(clone: Path) -> list[str] | None:
    """The file names on the default branch as its host has them now, or as the clone has them when that fails."""
    with tempfile.TemporaryDirectory() as home:
        try:
            git("init", "-q", "--bare", home).check_returncode()
            url = origin(clone)
            got = git(
                "-C", home, "fetch", "-q", "--depth=1", "--filter=blob:none", "--", url, "HEAD", seconds=FETCH_SECONDS
            )
            if url and not got.returncode:
                return _names(Path(home), "FETCH_HEAD")
        except (OSError, subprocess.SubprocessError):
            pass
    return _names(clone, "refs/remotes/origin/HEAD") or _names(clone, "HEAD")


def judge(name: str, files: Iterable[str] | None, branch_only: bool, kit: Path = KIT) -> Repo:
    """A branch-only repo gets no file of the factory's, so its profile is the kit's and nothing else is asked."""
    in_kit = (kit / "repo_profiles" / name / "PROFILE.md").is_file()
    if files is None:
        return Repo(name, branch_only, None)
    names = list(files)
    missing = [part for part in PARTS if not any(re.search(part.pattern, file, re.IGNORECASE) for file in names)]
    if in_kit:
        missing = [part for part in missing if part.name != "Profile"]
    if branch_only:
        missing = [part for part in missing if part.name != "Agent instructions"]
        if not in_kit and PARTS[0] not in missing:
            missing.insert(0, PARTS[0])
    return Repo(name, branch_only, tuple(missing))


def look(cfg: dict, root: Path = KIT, only: Iterable[str] = ()) -> list[Repo]:
    names = sorted(only or Scope.from_config(cfg.get("scope")).repos)
    listed = services.branch_only(cfg)

    def one(name: str) -> Repo:
        clone = source_of(root, name)
        return judge(name, newest(clone) if clone else None, name in listed)

    with ThreadPoolExecutor(max(1, min(8, len(names)))) as pool:
        return list(pool.map(one, names))


def title(name: str) -> str:
    return f"Set up {name} for the software factory"


def ticket(repo: Repo) -> str:
    """The setup ticket's text. It asks for files that only add, and for a to-do where more is missing."""
    lacks = "\n".join(f"- {part.name}: {part.why}" for part in repo.missing or ())
    if repo.branch_only:
        return _kit_ticket(repo, lacks)
    if repo.missing is None:
        found = "Nobody has looked yet at what it lacks. Look first."
    else:
        found = f"It lacks:\n\n{lacks}" if lacks else "It lacks nothing that its file names show."
    return f"""Give `{repo.name}` what an agent needs to work on it without asking how. Follow "Set up a repo" in the
`onboard` skill.

{found}

This ticket asks for the new files `{profiles.IN_REPO}` and, where the repo has no `AGENTS.md` or `CLAUDE.md`,
`AGENTS.md`. It changes no code, test, CI file or lint setting.

## Acceptance criteria

- `{profiles.IN_REPO}` has the commands to build, test and lint, taken from what CI runs. A command nobody ran is
  marked (unverified), and a section nobody knows the answer to is left out.
- `AGENTS.md`, if it is new, says in a few lines what the repo is and points to the profile. It repeats no command.
- What only the team can answer is in the MR as numbered questions.
- For missing tests or CI there is a file in `.software-factory/TODO/` that says what to add first.
- In the factory's folder, `python3 -B -m factory.onboard {repo.name} --path <the clone>` says that it is ready."""


def _kit_ticket(repo: Repo, lacks: str) -> str:
    """A branch-only repo gets no file of the factory's: they go into this kit, in an MR there."""
    profile, kit = f"repo_profiles/{repo.name}/PROFILE.md", kit_name()
    found = f"It lacks:\n\n{lacks}" if lacks else "Nobody has looked yet at what it lacks. Look first."
    return f"""Give the factory what an agent needs to work on `{repo.name}` without asking how. Follow "Set up a
repo" in the `onboard` skill, "Branch-only repos".

`{repo.name}` is branch-only, so it gets no file, commit or branch from this ticket. Read it, and put the files into the
factory's own repo, `{kit}`: make a clone of that for this ticket with
`python3 -B -m factory.workspaces <this ticket> {kit}`, and open the MR there.

{found}

This ticket asks for the new file `{profile}` in `{kit}`. It changes nothing else of the factory's.

## Acceptance criteria

- `{profile}` in `{kit}` has the commands to build, test and lint, taken from what CI runs. A command nobody ran is
  marked (unverified), and a section nobody knows the answer to is left out.
- Nothing is pushed to `{repo.name}`.
- What only the team can answer is in the MR as numbered questions.
- For missing tests or CI there is a file in `.software-factory/TODO/` of `{kit}` that says what to add first.
- In the clone of `{kit}`, `python3 -B -m factory.onboard {repo.name} --path <the clone of {repo.name}> --config
  <the factory's folder>/factory.toml` says that it is ready."""


def report(repo: Repo) -> str:
    if repo.missing is None:
        return f"{repo.name}: not cloned here, so nobody could look. /workspace add <its address> clones it."
    head = f"{repo.name}: {'ready' if repo.ready else 'not set up yet'}"
    where = " (in the factory's folder: it is branch-only)" if repo.branch_only else ""
    lines = [
        f"  {'missing' if part in repo.missing else 'has'}  {part.name}: {part.why}"
        f"{where if part.name == 'Profile' else ''}"
        for part in PARTS
        if not (repo.branch_only and part.name == "Agent instructions")
    ]
    return "\n".join([head, *lines])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Say what each repo still needs before the factory works on it.")
    parser.add_argument("repo", nargs="*", help="every repo in [scope] when left out")
    parser.add_argument("--config", default="factory.toml")
    parser.add_argument("--path", type=Path, help="look at what is committed in this clone of the one repo")
    parser.add_argument("--ticket", action="store_true", help="print the setup ticket's text for the one repo")
    args = parser.parse_args(argv)
    if (args.path or args.ticket) and len(args.repo) != 1:
        parser.error("--path and --ticket take one repo")
    cfg = load_config(args.config) if Path(args.config).exists() else {}
    if args.path:
        files = _names(args.path, "HEAD")
        if files is None:
            parser.error(f"{args.path} is no clone with a commit")
        repos = [judge(args.repo[0], files, args.repo[0] in services.branch_only(cfg))]
    elif not (args.repo or cfg):
        raise SystemExit(f"There is no {args.config}. Make one with: python3 -m factory setup")
    else:
        repos = look(cfg, only=args.repo)
    if args.ticket:
        print(f"{title(repos[0].name)}\n\n{ticket(repos[0])}")
        return 0
    print("\n\n".join(map(report, repos)))
    return 0 if all(repo.ready for repo in repos) else 1


if __name__ == "__main__":
    sys.exit(main())
