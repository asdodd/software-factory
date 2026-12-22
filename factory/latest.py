"""The latest message an agent wrote, from the session logs Claude Code keeps on this machine.

The text may quote tickets and repos, and no check has read it. Show it to a
person; never write it to a file or to output an agent could read. A session
Claude Code has no log of, such as one of Codex's, has no message.
"""

import json
import os
import re
from collections.abc import Iterable
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

TAIL = 2 * 1024 * 1024
SESSION = re.compile(r"[A-Za-z0-9-]+")
BAD = (ValueError, TypeError, AttributeError, KeyError)


class Message(NamedTuple):
    at: float
    text: str


def logs_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def _message(line: bytes) -> Message | None:
    entry = json.loads(line)
    if entry["type"] != "assistant" or entry.get("isSidechain"):
        return None
    text = "\n".join(block["text"] for block in entry["message"]["content"] if block["type"] == "text").strip()
    return Message(datetime.fromisoformat(entry["timestamp"]).timestamp(), text) if text else None


@lru_cache(maxsize=256)
def _last(path: Path, size: int, changed: int) -> Message | None:
    """The last message in the log's tail. Size and change time are there so that a log is read once per change."""
    with open(path, "rb") as f:
        f.seek(max(0, size - TAIL))
        lines = f.read().splitlines()
    for line in reversed(lines):
        if b'"assistant"' not in line:
            continue
        try:
            message = _message(line)
        except BAD:
            continue
        if message:
            return message
    return None


def latest(logs: Path, sessions: Iterable[object]) -> Message | None:
    """The newest message in any of these sessions."""
    found = []
    for session in {s for s in sessions if isinstance(s, str) and SESSION.fullmatch(s)}:
        for path in logs.glob(f"*/{session}.jsonl"):
            try:
                stat = path.stat()
                found.append(_last(path, stat.st_size, stat.st_mtime_ns))
            except OSError:
                continue
    return max((m for m in found if m), default=None)
