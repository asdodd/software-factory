"""How long each repo's CI takes, learned from its own runs, and when to look at it next.

Durations of passed runs are kept per repo. A failed run often stops early, so
it says nothing about how long a pass takes.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from statistics import median

from factory.store import ci_dir, write_atomic

CI_FILES = re.compile(
    r"^(\.gitlab-ci\.yml|\.github/workflows/[^/]+\.ya?ml|bitbucket-pipelines\.yml|Jenkinsfile|\.circleci/config\.yml"
    r"|azure-pipelines\.yml|\.travis\.yml|\.drone\.yml|\.buildkite/pipeline\.yml)$"
)
CI_FOLDERS = (".github", ".github/workflows", ".circleci", ".buildkite")

KEEP = 20
MARGIN = 1.1
UNKNOWN_FIRST_LOOK = 60
RETRY_MIN: float = 60
WAIT_MAX = 6 * 3600
STUCK_FACTOR = 4
STUCK_MIN = 4 * 3600
STUCK_UNKNOWN = 12 * 3600


def _path(state_dir: str | Path, repo: str) -> Path:
    return ci_dir(state_dir) / f"{repo.replace('/', '__')}.json"


def durations(state_dir: str | Path, repo: str) -> list[float]:
    path = _path(state_dir, repo)
    return json.loads(path.read_text()) if path.exists() else []


def learn(state_dir: str | Path, repo: str, seconds: float) -> None:
    if seconds > 0:
        write_atomic(_path(state_dir, repo), json.dumps([*durations(state_dir, repo), seconds][-KEEP:]) + "\n")


def typical(state_dir: str | Path, repo: str) -> float | None:
    known = durations(state_dir, repo)
    return median(known) if known else None


def next_look(now: float, started: float, usual: float | None) -> float:
    """Just after the run usually ends; past that, or with no history, ever less often."""
    if usual is None:
        wait = max(UNKNOWN_FIRST_LOOK, (now - started) / 2)
    else:
        due = started + usual * MARGIN
        wait = due - now if due > now else max(RETRY_MIN, usual / 10)
    return now + min(wait, WAIT_MAX)


def stuck(now: float, started: float, usual: float | None) -> bool:
    limit = STUCK_UNKNOWN if usual is None else max(STUCK_MIN, STUCK_FACTOR * usual)
    return now - started > limit


def typical_minutes(state_dir: str | Path) -> dict[str, float]:
    files = sorted(ci_dir(state_dir).glob("[!.]*.json"))
    found = {p.stem.replace("__", "/"): json.loads(p.read_text()) for p in files}
    return {repo: round(median(known) / 60, 1) for repo, known in found.items() if known}


def ci_id(repo: str) -> str:
    """The id of the box in a plan that adds CI to the repo."""
    return "ci" + hashlib.sha256(repo.encode()).hexdigest()[:10]


def holds_ci(files: Iterable[str]) -> bool:
    return any(CI_FILES.match(name) for name in files)


def listed_ci(listing: Callable[[str], list[str]]) -> bool:
    """Whether a commit holds a CI file. `listing` gives the full paths of what is in a folder of it, "" its top."""
    found = listing("")
    for folder in CI_FOLDERS:
        if folder in found:
            found += listing(folder)
    return holds_ci(found)
