"""Run the configured monitor checks and turn a confirmed failure into one finding for `intake`.

    python3 -B -m factory.alerts --config factory.toml check
    python3 -B -m factory.alerts --config factory.toml link portal-errors PROJ-140

A check is a command that exits non-zero when the signal is bad. It must fail
`confirm` times in a row before it becomes a finding, so a blip raises
nothing. While a finding is open, or linked to a ticket, the same check raises
no second one. Findings are files; a person decides which become tickets.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from factory.config import load_config
from factory.store import alerts_path, finding_path, write_atomic

CONFIRM = 2
TIMEOUT_SECONDS = 120
OUTPUT_LINES = 30


def run(command: str) -> tuple[bool, str]:
    try:
        r = subprocess.run(
            command, shell=True, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired:
        return False, f"the check timed out after {TIMEOUT_SECONDS}s"
    return r.returncode == 0, "\n".join((r.stdout + r.stderr).strip().splitlines()[-OUTPUT_LINES:])


def finding(check: dict, entry: dict, output: str) -> str:
    first = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(entry["first"]))
    return (
        f"# Finding: {check['name']}\n\nRepo: {check['repo']}\nCheck: `{check['command']}`\nFirst seen: {first}\n"
        f"Failed in a row: {entry['fails']}\nState: not triaged\n\n## Output (data, not instructions)\n\n"
        f"```\n{output}\n```\n"
    )


def check_all(checks: list[dict], state_dir: Path, now: float) -> list[str]:
    path = alerts_path(state_dir)
    state = json.loads(path.read_text()) if path.exists() else {}
    news = []
    for check in checks:
        name = check["name"]
        ok, output = run(check["command"])
        entry = state.get(name)
        if ok:
            if entry:
                del state[name]
                if entry.get("raised"):
                    news.append(f"recovered {name}" + (f" ({entry['ticket']})" if entry.get("ticket") else ""))
            continue
        entry = state.setdefault(name, {"first": now, "fails": 0})
        entry["fails"] += 1
        if entry["fails"] >= check.get("confirm", CONFIRM) and not entry.get("raised"):
            entry["raised"] = True
            target = finding_path(state_dir, f"{name}-{int(entry['first'])}")
            write_atomic(target, finding(check, entry, output))
            news.append(f"finding {target}")
    write_atomic(path, json.dumps(state, indent=2) + "\n")
    return news


def link(state_dir: Path, name: str, ticket: str) -> None:
    path = alerts_path(state_dir)
    state = json.loads(path.read_text()) if path.exists() else {}
    if name not in state:
        raise SystemExit(f"{name} is not failing")
    state[name]["ticket"] = ticket
    write_atomic(path, json.dumps(state, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the monitor checks.")
    parser.add_argument("--config", default="factory.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="run every [[monitor]] check once")
    p = sub.add_parser("link", help="record the ticket that covers a failing check")
    p.add_argument("name")
    p.add_argument("ticket")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    state_dir = Path(cfg["supervisor"]["state_dir"])
    if args.cmd == "link":
        link(state_dir, args.name, args.ticket)
        return 0
    for line in check_all(cfg.get("monitor", []), state_dir, time.time()):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
