"""Find friction in Claude Code transcripts: failed calls, repeats, corrections, waits.

    python3 -B -m factory.friction --days 7

Reads ~/.claude/projects/<workspace>/*.jsonl and prints counts per session, then
the patterns that repeat across sessions. It prints tool names and the first
line of each error, never a whole message.
"""

import argparse
import json
import re
import sys
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from factory.remote import timestamp

CORRECTION = re.compile(r"^\s*(no\b|don'?t|stop\b|wrong|instead|that'?s not|i said|i asked|undo|revert)", re.IGNORECASE)
RATE_LIMIT = re.compile(r"\b429\b|rate.?limit|overloaded", re.IGNORECASE)
WAIT_SECONDS = 120
REPEATS = 2


@dataclass
class Session:
    name: str
    requests: set[str] = field(default_factory=set)
    corrections: int = 0
    rate_limits: int = 0
    waited: float = 0.0
    errors: Counter[str] = field(default_factory=Counter)
    repeated: Counter[str] = field(default_factory=Counter)


def rows(path: Path) -> Iterator[dict]:
    for line in path.read_text(errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and isinstance(row.get("message"), dict):
            yield row


def _first_line(content: object) -> str:
    if isinstance(content, list):
        content = " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    lines = str(content).strip().splitlines()
    return re.sub(r"\d+", "N", lines[0])[:100] if lines else "empty error"


def read(path: Path) -> Session:
    s = Session(path.stem)
    calls: dict[str, tuple[str, float]] = {}
    seen: Counter[str] = Counter()
    for row in rows(path):
        message = row["message"]
        at = timestamp(row["timestamp"]) if row.get("timestamp") else 0.0
        content = message.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
        if row.get("type") == "assistant":
            s.requests.add(message.get("id") or row.get("uuid", ""))
        for b in blocks:
            if b.get("type") == "tool_use":
                calls[b["id"]] = (b["name"], at)
                call = f"{b['name']} {json.dumps(b.get('input'), sort_keys=True)}"
                seen[call] += 1
                if seen[call] == REPEATS:
                    s.repeated[b["name"]] += 1
            elif b.get("type") == "tool_result":
                name, began = calls.get(b.get("tool_use_id", ""), ("?", at))
                s.waited += at - began if at - began > WAIT_SECONDS else 0
                if b.get("is_error"):
                    s.errors[f"{name}: {_first_line(b.get('content'))}"] += 1
                    s.rate_limits += bool(RATE_LIMIT.search(str(b.get("content"))))
            elif b.get("type") == "text" and row.get("type") == "user" and CORRECTION.match(str(b.get("text"))):
                s.corrections += 1
    return s


def patterns(sessions: list[Session]) -> list[tuple[str, int, int]]:
    """(error, times, sessions) for every error seen more than once, worst first."""
    times: Counter[str] = Counter()
    spread: Counter[str] = Counter()
    for s in sessions:
        times.update(s.errors)
        spread.update(s.errors.keys())
    return sorted(((e, n, spread[e]) for e, n in times.items() if n >= REPEATS), key=lambda x: (-x[2], -x[1], x[0]))


def default_dir() -> Path:
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Find friction in Claude Code transcripts.")
    parser.add_argument("--dir", type=Path, default=default_dir())
    parser.add_argument("--days", type=float, default=30)
    args = parser.parse_args(argv)
    since = time.time() - args.days * 86400
    sessions = [read(p) for p in sorted(args.dir.glob("*.jsonl")) if p.stat().st_mtime >= since]
    print("session\trequests\tfailed calls\trepeated calls\tcorrections\trate limits\tminutes waited")
    for s in sessions:
        print(
            f"{s.name}\t{len(s.requests)}\t{s.errors.total()}\t{s.repeated.total()}\t{s.corrections}\t"
            f"{s.rate_limits}\t{s.waited / 60:.0f}"
        )
    for error, count, spread in patterns(sessions):
        print(f"pattern: {count} times in {spread} session(s): {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
