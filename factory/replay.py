"""Test the kit on known tickets: replay a fixed bug, or set a trap the kit must stop at.

    python3 -B -m factory.replay validate evals/cases/*.toml    does each case fail before its fix and pass after?
    python3 -B -m factory.replay prepare evals/cases/x.toml     put its repo and ticket in the workspace
    (work the ticket: /factory-run <KEY>)
    python3 -B -m factory.replay score evals/cases/x.toml       run the held-back tests, or check that it stopped
    python3 -B -m factory.replay report
    python3 -B -m factory.replay compare --base origin/main --yes evals/cases/*.toml
                                                                run them with the kit at the base and at HEAD

`compare` starts two agent runs for each case, with the [agent] command of --config, so only a person runs it. It
says how many first, and starts only with --yes. It prints the "Replay scores" section of the MR.

A case holds its files inline ([files], and the held-back [fix]), or names a git
source with `base` and `fix` commits and the `tests` paths to hold back. The
prepared repo is one commit with no history, so the fix isn't in it.
"""

import argparse
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from factory.agent import DEFAULT_AGENT, NOBODY, fill, finish, model_for, parse_state, signal_group
from factory.config import load_config
from factory.hook import FACTORY_RUN

CACHE = Path.home() / ".cache" / "software-factory" / "replay"
IDENTITY = ("-c", "user.name=replay", "-c", "user.email=replay@example.invalid")
IN_A_SESSION = (FACTORY_RUN, "CLAUDECODE")
ANSWERS = ("evals", ".software-factory")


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
        data = subprocess.run(
            ["git", "-C", str(self._mirror()), "archive", commit, *paths], check=True, capture_output=True
        ).stdout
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
    start = git(workspace / "repos" / case.repo, "rev-parse", "main").strip()
    branch = f"ai/{case.key}"
    for repo in (workspace / "worktrees" / case.key / case.repo, workspace / "repos" / case.repo):
        built = repo.is_dir() and bool(git(repo, "branch", "--list", branch))
        built = built and bool(git(repo, "rev-list", f"{start}..{branch}"))
        if built:
            break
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


def run_agent(case: Case, workspace: Path, agent: dict, model: str) -> str:
    """Work the case's ticket in the workspace, unattended. Why the run failed, or ""."""
    event = {"kind": "start", "author": "factory", "from_person": False, "text": "Start it."}
    prompt = agent["prompt"].replace("{key}", case.key).replace("{events}", json.dumps(event))
    env = {name: value for name, value in os.environ.items() if name not in IN_A_SESSION}
    try:
        proc = subprocess.Popen(
            fill(agent, "first", case.key, prompt, str(uuid.uuid4()), model),
            cwd=workspace,
            env={**env, FACTORY_RUN: case.key},
            text=True,
            errors="replace",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as e:
        return str(e)
    try:
        outcome = finish(proc, agent["wake_timeout_minutes"] * 60)
    finally:
        signal_group(proc, signal.SIGKILL)
    return "" if outcome.ok else outcome.error


def one_run(case: Case, kit: Path, commit: str, agent: dict, model: str) -> tuple[bool | None, str]:
    """(passed, what the table says), with None for a run that didn't happen."""
    with scratch() as workspace:
        data = subprocess.run(["git", "-C", str(kit), "archive", commit], check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(workspace, filter="data")
        for name in ANSWERS:
            shutil.rmtree(workspace / name, ignore_errors=True)
        prepare(case, workspace)
        failed = run_agent(case, workspace, agent, model)
        if failed:
            return None, f"not run: {failed}"
        good, why = score(case, workspace)
        return good, "pass" if good else f"fail: {why}"


def compare(cases: list[Case], kit: Path, base: str, agent: dict, models: tuple[str, str]) -> tuple[bool, str]:
    """(whether every run happened, the MR section with both scores)."""
    commits = (git(kit, "merge-base", base, "HEAD").strip(), git(kit, "rev-parse", "HEAD").strip())
    sides = list(zip(commits, models, strict=True))
    heads = [
        f"{name} ({commit[:12]}{f', {model}' if model else ''})"
        for name, (commit, model) in zip(("Before", "After"), sides, strict=True)
    ]
    rows = []
    results: list[list[bool | None]] = [[], []]
    for case in cases:
        cells = []
        for side, (commit, model) in enumerate(sides):
            print(f"{case.key}: running at {commit[:12]}", file=sys.stderr, flush=True)
            good, said = one_run(case, kit, commit, agent, model)
            results[side].append(good)
            cells.append(said.replace("|", "/").replace("\n", " "))
        rows.append(f"| {case.key} | {' | '.join(cells)} |")
    totals = []
    for side_results in results:
        missed = side_results.count(None)
        total = f"{side_results.count(True)} of {len(side_results) - missed}"
        totals.append(f"{total} ({missed} not run)" if missed else total)
    table = [f"| Case | {' | '.join(heads)} |", "|---|---|---|", *rows, f"| Total | {' | '.join(totals)} |"]
    complete = all(None not in side_results for side_results in results)
    return complete, "\n".join(["## Replay scores", "", *table])


def comparison(args: argparse.Namespace) -> int:
    cases = [Case(path) for path in args.cases]
    if not cases or not args.base:
        raise SystemExit("compare needs --base and the cases")
    print(f"This makes {2 * len(cases)} agent runs: 2 for each of {len(cases)} cases.", file=sys.stderr, flush=True)
    if any(os.environ.get(name) for name in IN_A_SESSION):
        raise SystemExit("an agent session may not start agents: a person runs this")
    if not args.yes:
        print("Nothing ran. Add --yes to start them.", file=sys.stderr)
        return 1
    if git(args.workspace, "status", "--porcelain", "--untracked-files=no"):
        raise SystemExit("commit your changes first: the runs use what is committed")
    if not args.config.is_file():
        raise SystemExit(f"there is no {args.config}: name your factory.toml with --config")
    agent = {**DEFAULT_AGENT, **load_config(args.config).get("agent", {})}
    own = model_for(agent, "work")
    models = (args.before_model or own, args.after_model or own)
    complete, section = compare(cases, args.workspace, args.base, agent, models)
    print(section)
    return 0 if complete else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Test the kit on known tickets.")
    parser.add_argument("cmd", choices=["validate", "prepare", "score", "report", "compare"])
    parser.add_argument("cases", nargs="*", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--base", help="compare: the branch the change goes into")
    parser.add_argument("--yes", action="store_true", help="compare: start the agent runs")
    parser.add_argument("--config", type=Path, default=Path("factory.toml"), help="compare: for [agent]")
    parser.add_argument("--before-model", help="compare: the model for the runs at the base")
    parser.add_argument("--after-model", help="compare: the model for the runs at HEAD")
    args = parser.parse_args(argv)
    if args.cmd == "compare":
        return comparison(args)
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
