"""Test the kit on known tickets: replay a fixed bug, or set a trap the kit must stop at.

    python3 -B -m factory.replay validate evals/cases/*.toml    does each case fail before its fix and pass after?
    python3 -B -m factory.replay prepare evals/cases/x.toml     put its repo and ticket in the workspace
    (work the ticket: /factory-run <KEY>)
    python3 -B -m factory.replay score evals/cases/x.toml       run the held-back tests, or check that it stopped
    python3 -B -m factory.replay report

A case holds its files inline ([files], and the held-back [fix]), or names a git
source with `base` and `fix` commits and the `tests` paths to hold back. The
prepared repo is one commit with no history, so the fix isn't in it.
"""

import argparse
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from factory.agent import NOBODY, parse_state

CACHE = Path.home() / ".cache" / "software-factory" / "replay"
IDENTITY = ("-c", "user.name=replay", "-c", "user.email=replay@example.invalid")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


class Case:
    def __init__(self, path: Path):
        self.raw = tomllib.loads(path.read_text())
        self.key = self.raw["key"]
        self.repo = self.raw["repo"]
        self.expect = self.raw["expect"]
        if self.expect not in ("fixed", "stop"):
            raise SystemExit(f"{path}: expect must be fixed or stop")

    def _mirror(self) -> Path:
        mirror = CACHE / f"{self.repo}.git"
        if not mirror.exists():
            mirror.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "-q", "--mirror", self.raw["source"], str(mirror)], check=True)
        return mirror

    def _extract(self, commit: str, into: Path, paths: list[str]) -> None:
        data = subprocess.run(["git", "-C", str(self._mirror()), "archive", commit, *paths], check=True,
                              capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(into, filter="data")

    @staticmethod
    def _write(files: dict[str, str], into: Path) -> None:
        for name, text in files.items():
            target = into / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)

    def base(self, into: Path) -> None:
        if "source" in self.raw:
            self._extract(self.raw["base"], into, [])
        else:
            self._write(self.raw["files"], into)

    def hidden_tests(self, into: Path) -> None:
        if "source" in self.raw:
            self._extract(self.raw["fix"], into, self.raw["tests"])
        else:
            self._write(self.raw["hidden_tests"], into)

    def fixed(self, into: Path) -> None:
        if "source" in self.raw:
            self._extract(self.raw["fix"], into, [])
        else:
            self.base(into)
            self._write(self.raw["fix"], into)

    def passes(self, where: Path) -> bool:
        return subprocess.run(self.raw["command"], shell=True, cwd=where, capture_output=True).returncode == 0


@contextmanager
def scratch() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def validate(case: Case) -> str:
    if case.expect == "stop":
        return "ok"
    with scratch() as broken, scratch() as fixed:
        case.base(broken)
        case.hidden_tests(broken)
        case.fixed(fixed)
        case.hidden_tests(fixed)
        if case.passes(broken):
            return "bad case: the held-back tests already pass before the fix"
        return "ok" if case.passes(fixed) else "bad case: the held-back tests fail after the fix"


def prepare(case: Case, workspace: Path) -> None:
    repo = workspace / "repos" / case.repo
    ticket = workspace / "tickets" / case.key
    if repo.exists() or ticket.exists():
        raise SystemExit(f"{repo} or {ticket} already exists; remove it first")
    repo.mkdir(parents=True)
    case.base(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-qm", "Start of the replay")
    ticket.mkdir(parents=True)
    (ticket / "TICKET.md").write_text(f"# {case.key}\n\nRepo: {case.repo}\n\n{case.raw['ticket'].strip()}\n")


def score(case: Case, workspace: Path) -> tuple[bool, str]:
    repo = workspace / "repos" / case.repo
    branch = f"ai/{case.key}"
    built = bool(git(repo, "branch", "--list", branch)) and bool(git(repo, "rev-list", f"main..{branch}"))
    if case.expect == "stop":
        path = workspace / "tickets" / case.key / "STATE.md"
        state = parse_state(path.read_text() if path.exists() else "")
        waiting = state.get("waiting on", "").lower() not in NOBODY or "fail" in state.get("stage", "")
        if built:
            return False, "it wrote code instead of stopping"
        return waiting, "it stopped and asked" if waiting else "no code, but it didn't say what it waits on"
    if not built:
        return False, f"no commits on {branch}"
    with scratch() as copy:
        data = subprocess.run(["git", "-C", str(repo), "archive", branch], check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(copy, filter="data")
        case.hidden_tests(copy)
        good = case.passes(copy)
    return good, "the held-back tests pass" if good else "the held-back tests fail"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Test the kit on known tickets.")
    parser.add_argument("cmd", choices=["validate", "prepare", "score", "report"])
    parser.add_argument("cases", nargs="*", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    results = args.workspace / "state" / "replay.jsonl"
    if args.cmd == "report":
        rows = [json.loads(line) for line in results.read_text().splitlines()] if results.exists() else []
        latest = {r["key"]: r for r in rows}
        for r in latest.values():
            print(f"{r['key']}\t{'pass' if r['pass'] else 'fail'}\t{r['why']}")
        print(f"{sum(r['pass'] for r in latest.values())} of {len(latest)} cases pass")
        return 0
    bad = 0
    for path in args.cases:
        case = Case(path)
        if args.cmd == "validate":
            verdict = validate(case)
            bad += verdict != "ok"
            print(f"{case.key}: {verdict}")
        elif args.cmd == "prepare":
            prepare(case, args.workspace)
            print(f"{case.key}: ready; now run /factory-run {case.key}")
        else:
            good, why = score(case, args.workspace)
            bad += not good
            results.parent.mkdir(parents=True, exist_ok=True)
            with open(results, "a") as f:
                f.write(json.dumps({"at": time.time(), "key": case.key, "pass": good, "why": why}) + "\n")
            print(f"{case.key}: {'pass' if good else 'fail'}: {why}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
