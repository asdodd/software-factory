"""team.toml: the settings a team's factories share, committed only in private copies of the kit.

It sits beside factory.toml and uses the same table names. What it sets wins over factory.toml; its two lists are
added to your own. Only what is allowed here is taken: nothing that runs a command, says where a token goes or
says who may approve. Reading it never raises: what can't be used is left out and named.

git runs this file by its path as a pre-push hook, so it imports only the standard library.
"""

import re
import shlex
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NAME = "team.toml"
PUBLIC = "asdodd/software-factory"
PUBLIC_HOSTS = ("github.com", "ssh.github.com")
REMOTE = re.compile(r"(?:\w+://)?(?:[^@/]+@)?([^:/]+)(?::\d+)?[:/](.+?)(?:\.git)?/?")
MOST = 1_000_000
MARK = "# software-factory: keeps team.toml out of other repos"

Check = Callable[[Any], str]


def _number(low: float, whole: bool = False) -> Check:
    def check(value: Any) -> str:
        kinds = int if whole else (int, float)
        good = isinstance(value, kinds) and not isinstance(value, bool) and low <= value <= MOST
        return "" if good else f"should be {'a whole number' if whole else 'a number'} from {low:g} to {MOST}"

    return check


def _one_of(*choices: str) -> Check:
    return lambda value: "" if value in choices else f"should be one of {', '.join(choices)}"


def _switch(value: Any) -> str:
    return "" if isinstance(value, bool) else "should be true or false"


def _word(value: Any) -> str:
    good = isinstance(value, str) and re.fullmatch(r"[^\s,\"'\\]+", value)
    return "" if good else "should be one name, without spaces"


def _words(value: Any) -> str:
    good = isinstance(value, list) and not any(_word(one) for one in value)
    return "" if good else 'should be a list of names, such as ["coverage-bot"]'


def _shown_models(value: Any) -> str:
    good = isinstance(value, dict) and all(isinstance(one, str) for one in value.values())
    return "" if good else "should be a table of model IDs and the names to show"


ALLOWED: dict[str, Check] = {
    "scope.ignore": _words,
    "code.branch_only": _words,
    "supervisor.max_tickets": _number(1, whole=True),
    "supervisor.max_agents": _number(1, whole=True),
    "supervisor.max_per_model": _number(0, whole=True),
    "supervisor.claim": _one_of("pick", "auto"),
    "supervisor.finish_merged": _switch,
    "supervisor.lesson_hours": _number(0, whole=True),
    "supervisor.look_seconds": _number(5),
    "supervisor.idle_look_seconds": _number(5),
    "supervisor.poll_minutes": _number(0),
    "supervisor.conflict_minutes": _number(0),
    "supervisor.lease_minutes": _number(2),
    "supervisor.max_failures": _number(1, whole=True),
    "supervisor.max_restarts": _number(0, whole=True),
    "agent.models.work": _word,
    "agent.models.review": _word,
    "agent.max_reviews": _number(0, whole=True),
    "agent.quiet_minutes": _number(0),
    "agent.max_hold_minutes": _number(0),
    "agent.wake_timeout_minutes": _number(1),
    "agent.max_auto_wakes": _number(1, whole=True),
    "environments.every_minutes": _number(0.5),
    "environments.keep_days": _number(1, whole=True),
    "limits.by": _one_of("auto", "requests", "tokens", "subscription"),
    "limits.every_minutes": _number(0),
    "limits.models": _shown_models,
}
JOINED = ("scope.ignore", "code.branch_only")


@dataclass(frozen=True)
class Team:
    """`settings` maps a name such as supervisor.max_agents to its value."""

    settings: dict[str, Any]
    problems: tuple[str, ...] = ()


def path_beside(config: str | Path) -> Path:
    return Path(config).parent / NAME


def read(config: str | Path) -> Team:
    """What the team's file beside this factory.toml sets."""
    try:
        given = tomllib.loads(path_beside(config).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Team({})
    except (OSError, ValueError, RecursionError) as e:
        return Team({}, (f"{NAME} can't be read, so none of it is used: {e}",))
    settings: dict[str, Any] = {}
    problems: list[str] = []
    _take(given, "", settings, problems)
    return Team(settings, tuple(problems))


def _take(table: dict, under: str, settings: dict[str, Any], problems: list[str]) -> None:
    for key, value in table.items():
        name = f"{under}{key}"
        check = ALLOWED.get(name)
        if check is None and isinstance(value, dict) and any(one.startswith(f"{name}.") for one in ALLOWED):
            _take(value, f"{name}.", settings, problems)
        elif check is None:
            problems.append(f"{NAME} can't set {name}, so it is left out")
        elif why := check(value):
            problems.append(f"{NAME}: {name} {why}, so it is left out")
        else:
            settings[name] = value


def over(own: dict, team: dict[str, Any]) -> dict:
    """factory.toml's settings with the team's laid over them."""
    cfg = own
    for name, value in team.items():
        cfg = _set(cfg, name.split("."), value, name, own)
    return cfg


def _set(cfg: dict, path: list[str], value: Any, name: str, own: dict) -> dict:
    key, *rest = path
    held = cfg.get(key)
    if rest:
        if held is not None and not isinstance(held, dict):
            return cfg
        return {**cfg, key: _set(held or {}, rest, value, name, own)}
    if name in JOINED:
        if held is not None and not isinstance(held, list):
            return cfg
        if name == "code.branch_only":
            projects = own.get("code", {}).get("projects", {})
            value = [one for one in value if isinstance(projects, dict) and one in projects]
        joined = [*(held or []), *(one for one in value if one not in (held or []))]
        return {**cfg, key: joined} if joined or held is not None else cfg
    if isinstance(value, dict) and isinstance(held, dict):
        value = {**held, **value}
    return {**cfg, key: value}


def _git(repo: str | Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60)


def is_public(url: str) -> bool:
    found = REMOTE.fullmatch(url.strip())
    return found is not None and found[1].lower() in PUBLIC_HOSTS and found[2].lower() == PUBLIC


def refused_in_ci(kit: Path, repository: str) -> bool:
    """Whether the public repo tracks the file. `repository` is GitHub Actions' GITHUB_REPOSITORY."""
    return repository.lower() == PUBLIC and bool(_git(kit, "ls-files", "--", NAME).stdout.strip())


def refusal(repo: str | Path, url: str, pushed: str) -> str:
    """Why this push may not go out, or "". `pushed` is what git gives a pre-push hook on standard input."""
    origin = _git(repo, "remote", "get-url", "--push", "origin").stdout.strip()
    if url == origin and not is_public(url):
        return ""
    for line in pushed.splitlines():
        commit = line.split()[1]
        if not commit.strip("0"):
            continue
        touched = _git(repo, "rev-list", "-1", commit, "--", f":(top){NAME}")
        if touched.stdout.strip() or touched.returncode:
            return f"Not pushed: these commits hold {NAME}, which only goes to your private copy (origin)."
    return ""


def install_hook(repo: str | Path) -> str:
    """Add the pre-push hook to a clone that holds the file. Returns what a person should know, or ""."""
    if not (Path(repo) / NAME).exists():
        return ""
    found = _git(repo, "rev-parse", "--git-path", "hooks/pre-push")
    if found.returncode:
        return f"{repo} has no git hooks folder, so nothing stops a push of {NAME} from it."
    hook = Path(repo) / found.stdout.strip()
    if hook.exists() and MARK not in hook.read_text(errors="replace"):
        return f"{hook} is yours and stays, so nothing there stops a push of {NAME}."
    script = shlex.quote(str(Path(__file__).resolve()))
    hook.parent.mkdir(parents=True, exist_ok=True)
    gone = shlex.quote(
        f"Not pushed: the check for {NAME} is gone with the kit that installed it. Delete {hook.resolve()} to push"
        " from this clone without the check. factory update puts it back only in the kit's own folder."
    )
    missing = f"[ -f {script} ] || {{ echo {gone} >&2; exit 1; }}"
    hook.write_text(f'#!/bin/sh\n{MARK}\n{missing}\nexec {shlex.quote(sys.executable)} -I -B {script} "$@"\n')
    hook.chmod(0o755)
    return ""


if __name__ == "__main__":
    if why := refusal(".", sys.argv[2], sys.stdin.read()):
        raise SystemExit(why)
