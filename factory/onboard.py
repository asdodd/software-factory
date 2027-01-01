"""What a repo needs before the factory works on it, and the ticket that has an agent add it.

    python3 -B -m factory.onboard                   # every repo in [scope]
    python3 -B -m factory.onboard portal            # one of them
    python3 -B -m factory.onboard portal --path .   # as committed in this clone, such as a ticket's
    python3 -B -m factory.onboard portal --ticket   # the setup ticket's text
    python3 -B -m factory.onboard portal --branch release/2.x

It reads file names only, so it can run before the guard has checked the repo. It exits with 1 when a repo
isn't ready.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from factory import knobs, profiles, repo_score, services
from factory.config import load_config
from factory.lessons import kit_name
from factory.mirror import git, origin
from factory.setup import Refused
from factory.tracker import Scope
from factory.version import KIT
from factory.workspaces import source_of

FETCH_SECONDS = 20
LEARNED = "LEARNED.md"
"""What a learning run found, and the commit it looked at. It is beside the profile, and there once that is merged."""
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
    """`missing` is None when nobody could look, because the repo or the branch isn't here. `branch` is the one that
    was looked at, or "" for the default one. `learned` is whether LEARNED is there (factory.learning)."""

    name: str
    branch_only: bool
    missing: tuple[Part, ...] | None
    branch: str = ""
    learned: bool = False

    @property
    def to_set_up(self) -> list[Part]:
        return [part for part in self.missing or () if part.setup]

    @property
    def ready(self) -> bool:
        return self.missing is not None and not self.to_set_up


def _names(clone: Path, ref: str) -> list[str] | None:
    listed = git("-C", clone, "ls-tree", "-r", "--name-only", "-z", ref)
    return None if listed.returncode else [name for name in listed.stdout.split("\0") if name]


def newest_here(clone: Path) -> list[str] | None:
    """The file names the clone has checked out."""
    return _names(clone, "HEAD")


def newest(clone: Path, branch: str = "") -> list[str] | None:
    """The file names on a branch, or the default one, as its host has them now, or as the clone has them when that
    fails."""
    wanted = f"refs/heads/{branch}" if branch else "HEAD"
    with tempfile.TemporaryDirectory() as home:
        try:
            git("init", "-q", "--bare", home).check_returncode()
            url = origin(clone)
            got = git(
                "-C", home, "fetch", "-q", "--depth=1", "--filter=blob:none", "--", url, wanted, seconds=FETCH_SECONDS
            )
            if url and not got.returncode:
                return _names(Path(home), "FETCH_HEAD")
        except (OSError, subprocess.SubprocessError):
            pass
    if branch:
        return _names(clone, f"refs/remotes/origin/{branch}") or _names(clone, f"refs/heads/{branch}")
    return _names(clone, "refs/remotes/origin/HEAD") or _names(clone, "HEAD")


def judge(name: str, files: Iterable[str] | None, branch_only: bool, kit: Path = KIT, branch: str = "") -> Repo:
    """A branch-only repo gets no file of the factory's, so its profile is the kit's and nothing else is asked."""
    in_kit = (kit / "repo_profiles" / name / "PROFILE.md").is_file()
    if files is None:
        return Repo(name, branch_only, None, branch)
    names = list(files)
    missing = [part for part in PARTS if not any(re.search(part.pattern, file, re.IGNORECASE) for file in names)]
    if in_kit:
        missing = [part for part in missing if part.name != "Profile"]
    if branch_only:
        missing = [part for part in missing if part.name != "Agent instructions"]
        if not in_kit and PARTS[0] not in missing:
            missing.insert(0, PARTS[0])
    own = str(Path(profiles.IN_REPO).with_name(LEARNED))
    learned = (kit / "repo_profiles" / name / LEARNED).is_file() or (not branch_only and own in names)
    return Repo(name, branch_only, tuple(missing), branch, learned)


def look(cfg: dict, root: Path = KIT, only: Iterable[str] = (), branches: Sequence[str] = ()) -> list[Repo]:
    """One for each branch of each repo: those given, else those [code.targets] lists, else the default one."""
    names = sorted(only or Scope.from_config(cfg.get("scope")).repos)
    listed, set_up = services.branch_only(cfg), services.target_lists(cfg)
    wanted = [(name, branch) for name in names for branch in branches or set_up.get(name) or [""]]

    def one(asked: tuple[str, str]) -> Repo:
        name, branch = asked
        clone = source_of(root, name)
        return judge(name, newest(clone, branch) if clone else None, name in listed, branch=branch)

    with ThreadPoolExecutor(max(1, min(8, len(wanted)))) as pool:
        return list(pool.map(one, wanted))


def choices(cfg: dict, root: Path, name: str, picked: Sequence[str] | None = None) -> dict:
    """What a person picks a setup ticket's branches from, and what each picked one lacks. The code tool lists the
    branches, with the default one first, which is picked."""
    names = services.make_tracker(cfg).branches_of(name)
    if picked is None:
        picked = [names[0], *services.target_lists(cfg).get(name, [])]
    picked = [branch for branch in dict.fromkeys(picked) if branch in names]
    repos = look(cfg, root, [name], picked) if picked else []
    found = {}
    for repo in repos:
        found[repo.branch] = {
            "ready": repo.ready,
            "parts": [
                {"name": part.name, "why": part.why, "missing": part in repo.missing}
                for part in PARTS
                if repo.missing is not None and not (repo.branch_only and part.name == "Agent instructions")
            ],
        }
    lacking = [repo for repo in repos if not repo.ready]
    return {
        "repo": name,
        "branches": [{"name": one, "default": one == names[0], **found.get(one, {})} for one in names],
        "picked": picked,
        "title": title(name),
        "text": ticket(lacking) if lacking else "",
    }


def keep_branches(config: str, name: str, picked: Sequence[str]) -> None:
    """Add the branches of a setup ticket to [code.targets], after the usual one, so that its line can name them."""
    cfg = load_config(config)
    names = services.make_tracker(cfg).branches_of(name)
    if unknown := [branch for branch in picked if branch not in names]:
        raise SystemExit(f"{name} has no branch {', '.join(unknown)}")
    held = services.target_lists(cfg).get(name)
    listed = list(dict.fromkeys([*(held or names[:1]), *picked]))
    if listed != (held or names[:1]):
        try:
            knobs.write(config, {("code", "targets", name): listed})
        except Refused as e:
            raise SystemExit(str(e)) from e


def title(name: str) -> str:
    return f"Set up {name} for the software factory"


def _lacks(repos: Sequence[Repo]) -> str:
    """What is missing, under each branch's name when there are several."""

    def parts(repo: Repo) -> str:
        return "\n".join(f"- {part.name}: {part.why}" for part in repo.missing or ())

    if len(repos) == 1:
        return parts(repos[0])
    return "\n\n".join(f"On `{one.branch}`:\n{parts(one) or '- Nobody has looked yet. Look first.'}" for one in repos)


def ticket(repos: Repo | Sequence[Repo]) -> str:
    """The setup ticket's text, for one repo and the branches of it that lack something. It asks for files that only
    add, and for a to-do where more is missing."""
    repos = [repos] if isinstance(repos, Repo) else list(repos)
    repo, lacks = repos[0], _lacks(repos)
    named = [f"`{one.branch}`" for one in repos if one.branch]
    if repo.branch_only:
        said = f"\n\nIts branches to look at: {', '.join(named)}. The files go into `{kit_name()}` once."
        return _kit_ticket(repo, lacks) + (said if named else "")
    if len(repos) == 1 and repo.missing is None:
        found = "Nobody has looked yet at what it lacks. Look first."
    else:
        found = f"It lacks:\n\n{lacks}" if lacks else "It lacks nothing that its file names show."
    into = ""
    if named:
        into = (
            f"\n\nOpen one MR into each of these branches, each with what that branch lacks: {', '.join(named)}.\n\n"
            f"Branches: {', '.join(one.branch for one in repos)}"
        )
    return f"""Give `{repo.name}` what an agent needs to work on it without asking how. Follow "Set up a repo" in the
`onboard` skill.

{found}

This ticket asks for the new files `{profiles.IN_REPO}`, `.software-factory/imports.toml` where the `import-rules`
skill finds parts worth keeping apart and, where the repo has no `AGENTS.md` or `CLAUDE.md`, `AGENTS.md`. It changes no
code, test, CI file or other lint setting.{into}

## Acceptance criteria

- `{profiles.IN_REPO}` has the commands to build, test and lint, taken from what CI runs. A command nobody ran is
  marked (unverified), and a section nobody knows the answer to is left out.
- `AGENTS.md`, if it is new, says in a few lines what the repo is and points to the profile. It repeats no command.
- Import rules, if added, pass on the code as it is now or say in the MR what already breaks them.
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

This ticket asks for the new file `{profile}` in `{kit}`, and `imports.toml` beside it where the `import-rules` skill
finds parts worth keeping apart. It changes nothing else of the factory's.

## Acceptance criteria

- `{profile}` in `{kit}` has the commands to build, test and lint, taken from what CI runs. A command nobody ran is
  marked (unverified), and a section nobody knows the answer to is left out.
- Nothing is pushed to `{repo.name}`.
- What only the team can answer is in the MR as numbered questions.
- For missing tests or CI there is a file in `.software-factory/TODO/` of `{kit}` that says what to add first.
- In the clone of `{kit}`, `python3 -B -m factory.onboard {repo.name} --path <the clone of {repo.name}> --config
  <the factory's folder>/factory.toml` says that it is ready."""


def report(repo: Repo) -> str:
    name = f"{repo.name} ({repo.branch})" if repo.branch else repo.name
    if repo.missing is None:
        return f"{name}: not cloned here, so nobody could look. /workspace add <its address> clones it."
    head = f"{name}: {'ready' if repo.ready else 'not set up yet'}"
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
    parser.add_argument("--branch", action="append", default=[], help="look at this branch; once for each")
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
        repos = look(cfg, only=args.repo, branches=args.branch)
    if args.ticket:
        print(f"{title(repos[0].name)}\n\n{ticket([one for one in repos if not one.ready] or repos)}")
        return 0
    print("\n\n".join(map(report, repos)))
    return 0 if all(repo.ready for repo in repos) else 1


if __name__ == "__main__":
    sys.exit(main())
