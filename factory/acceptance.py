"""Run a ticket's acceptance checks: each criterion in handoff.json with a `check` command.

    python3 -B -m factory.acceptance PROJ-123 --dir repos/portal --before   (before any code is written)
    python3 -B -m factory.acceptance PROJ-123 --dir repos/portal            (in the test stage)
    python3 -B -m factory.acceptance PROJ-123 --table                       (for the MR; runs nothing)

--before records which checks already pass; a check that passes before the
change can't prove the change. The later run sets each status and its evidence.
A criterion that only a person can judge has the status `person`, with the reason as its evidence.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from factory.store import write_atomic

TIMEOUT_SECONDS = 1800


RESULTS = {"pass": "✅ Pass", "person": "👤 Needs a person"}


def unmet(text: str) -> list[str]:
    """What still stands between a ticket's handoff.json and done. A file that isn't there says nothing."""
    if not text.strip():
        return []
    try:
        items = json.loads(text).get("acceptance") or []
        failing = [str(item["criterion"]) for item in items if item.get("status") not in RESULTS]
    except (ValueError, AttributeError, TypeError, KeyError):
        return ["handoff.json can't be read"]
    return failing if items else ["handoff.json lists no acceptance criteria"]


def _proof(evidence: object) -> str:
    if not isinstance(evidence, dict):
        return str(evidence or "Not checked")
    said = str(evidence.get("summary") or "")
    return f"`{evidence['command']}`: {said}" if evidence.get("command") else said


def table(items: list[dict]) -> str:
    """The criteria with how each came out, as Markdown."""
    rows = [("Acceptance criterion", "Result", "How it was checked"), ("---", "---", "---")]
    rows += [(i["criterion"], RESULTS.get(i.get("status", ""), "❌ Fail"), _proof(i.get("evidence"))) for i in items]
    return "\n".join(
        f"| {' | '.join(' '.join(str(cell).split()).replace('|', chr(92) + '|') for cell in row)} |" for row in rows
    )


def run_check(command: str, cwd: str) -> tuple[bool, str]:
    try:
        run = subprocess.run(
            command, shell=True, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired:
        return False, f"timed out after {TIMEOUT_SECONDS}s"
    lines = (run.stdout + run.stderr).strip().splitlines()
    return run.returncode == 0, f"exit {run.returncode}: {lines[-1] if lines else 'no output'}"


def judge(item: dict, cwd: str, before: bool) -> str:
    """Run one criterion's check, record the result in place, and describe it."""
    if not item.get("check"):
        return "manual: no check command; a person or the review confirms it"
    passed, summary = run_check(item["check"], cwd)
    if before:
        item["passed_before"] = passed
        return "already passes, so it can't prove the change" if passed else f"fails as it should ({summary})"
    item["status"] = "pass" if passed else "fail"
    item["evidence"] = {"command": item["check"], "result": item["status"], "summary": summary}
    if passed and "passed_before" not in item:
        return "pass, but it was never run before the change"
    if passed and item["passed_before"]:
        return f"pass, as before the change ({summary})"
    return f"{item['status']} ({summary})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a ticket's acceptance checks.")
    parser.add_argument("key")
    parser.add_argument("--dir", default=".", help="where the checks run")
    parser.add_argument("--tickets", default="tickets")
    parser.add_argument("--before", action="store_true", help="record the state before the change")
    parser.add_argument("--table", action="store_true", help="print the results so far as a table for the MR")
    args = parser.parse_args(argv)
    path = Path(args.tickets) / args.key / "handoff.json"
    handoff = json.loads(path.read_text())
    items = handoff.get("acceptance", [])
    if args.table:
        print(table(items))
        return 1 if unmet(json.dumps(handoff)) else 0
    for item in items:
        print(f"- {item['criterion']}: {judge(item, args.dir, args.before)}")
    write_atomic(path, json.dumps(handoff, indent=2) + "\n")
    checked = [i for i in items if i.get("check")]
    if args.before:
        good = any(not i["passed_before"] for i in checked)
        print(f"contract: {'ok' if good else 'proves nothing: no check fails before the change'}")
    else:
        good = bool(checked) and all(i["status"] == "pass" for i in checked)
        print(f"acceptance: {'pass' if good else 'fail'} ({len(items) - len(checked)} left to a person)")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
