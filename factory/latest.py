"""What an agent wrote, from the session logs Claude Code and Codex keep on this machine.

The text may quote tickets and repos, and no check has read it. Show it to a
person; never write it to a file or to output an agent could read. A session
with no log, or with one in a shape this doesn't know, has no message.

Codex's format, which may change, is from github.com/openai/codex at commit
f8cc658d4616a071489aa0d2d67a04b57cb20412, under codex-rs/:
rollout/src/recorder.rs and rollout_file_name.rs (where a log is and its
name), history/src/rollout_payload.rs (a line's "type" and "payload"),
protocol/src/models.rs (a message), rollout/src/policy.rs (messages are saved
as response items in every history mode) and
core/src/context/contextual_user_message.rs and the markers of each kind it
lists (what Codex itself sends as the user). Codex compresses a log after some days; a compressed one isn't read.
"""

import json
import os
import re
from collections.abc import Callable, Iterable
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

TAIL = 2 * 1024 * 1024
FROM_FACTORY = re.compile(r"(This is a new session for [^\n]*\n\n)?Factory ")
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
SESSION = re.compile(r"[A-Za-z0-9-]+")
CODEX_TAGS = (
    "environment_context|user_instructions|user_shell_command|turn_aborted|subagent_notification|"
    "agent_message_board_notification|recommended_plugins|skill|codex_internal_context|goal_context|hook_prompt|"
    r"external_[^\s>]+"
)
CODEX_OWN = re.compile(rf"\s*(# AGENTS\.md instructions|<({CODEX_TAGS})(?=[\s>])[^>]*>.*</\2>\s*$)", re.S | re.I)
BAD = (ValueError, TypeError, AttributeError, KeyError, RecursionError)


class Message(NamedTuple):
    at: float
    text: str


def logs_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def codex_dir() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"


def _logs_of(logs: Path, session: str) -> list[Path]:
    """The logs of one session: Claude Code's under logs, and Codex's, which has one more after a revert."""
    if not SESSION.fullmatch(session):
        return []
    codex = codex_dir()
    return [
        *logs.glob(f"*/{session}.jsonl"),
        *codex.glob(f"*/*/*/rollout-*-{session}.jsonl"),
        *codex.glob(f"*/*/*/rollout-*-{session}_*.jsonl"),
    ]


def _codex_turn(entry: dict) -> tuple[str, Message] | None:
    said = entry["payload"]
    if said["type"] != "message" or said["role"] not in ("assistant", "user"):
        return None
    agent = said["role"] == "assistant"
    kind = "output_text" if agent else "input_text"
    texts = [block["text"] for block in said["content"] if block["type"] == kind]
    text = "\n".join(t for t in texts if agent or not CODEX_OWN.match(t)).strip()
    if not text:
        return None
    who = "Agent" if agent else "Factory" if FROM_FACTORY.match(text) else "You"
    return who, Message(datetime.fromisoformat(entry["timestamp"]).timestamp(), text)


def _message(line: bytes) -> Message | None:
    entry = json.loads(line)
    if entry["type"] == "response_item":
        turn = _codex_turn(entry)
        return turn[1] if turn and turn[0] == "Agent" else None
    if entry["type"] != "assistant" or entry.get("isSidechain"):
        return None
    text = "\n".join(block["text"] for block in entry["message"]["content"] if block["type"] == "text").strip()
    return Message(datetime.fromisoformat(entry["timestamp"]).timestamp(), text) if text else None


def _act(line: bytes) -> Message | None:
    """What the agent did in this line: its own description of a tool call, or what it wrote."""
    entry = json.loads(line)
    if entry["type"] != "assistant" or entry.get("isSidechain"):
        return None
    calls = [block for block in entry["message"]["content"] if block["type"] == "tool_use"]
    if not calls:
        return _message(line)
    given = calls[-1]["input"]
    file = given.get("file_path")
    text = given.get("description") or calls[-1]["name"] + (f" {Path(file).name}" if file else "")
    return Message(datetime.fromisoformat(entry["timestamp"]).timestamp(), str(text))


@lru_cache(maxsize=256)
def _last(path: Path, size: int, changed: int, read: Callable[[bytes], Message | None]) -> Message | None:
    """The last message in the log's tail. Size and change time are there so that a log is read once per change."""
    with open(path, "rb") as f:
        f.seek(max(0, size - TAIL))
        lines = f.read().splitlines()
    for line in reversed(lines):
        if b'"assistant"' not in line:
            continue
        try:
            message = read(line)
        except BAD:
            continue
        if message:
            return message
    return None


def doing(logs: Path, session: object) -> Message | None:
    """What this session's agent did last, or None when the last thing it did was write a message."""
    act = _newest(logs, [session], _act)
    return None if act == latest(logs, [session]) else act


def latest(logs: Path, sessions: Iterable[object]) -> Message | None:
    """The newest message in any of these sessions."""
    return _newest(logs, sessions, _message)


def _newest(logs: Path, sessions: Iterable[object], read: Callable[[bytes], Message | None]) -> Message | None:
    found = []
    for session in {s for s in sessions if isinstance(s, str)}:
        for path in _logs_of(logs, session):
            try:
                stat = path.stat()
                found.append(_last(path, stat.st_size, stat.st_mtime_ns, read))
            except OSError:
                continue
    return max((m for m in found if m), default=None)


def _turn(line: bytes) -> tuple[str, Message] | None:
    """(who, message) for what a person, the factory or the agent said; None for tool calls and their results."""
    entry = json.loads(line)
    if entry["type"] == "response_item":
        return _codex_turn(entry)
    if entry["type"] == "assistant":
        message = _message(line)
        return ("Agent", message) if message else None
    if entry["type"] != "user" or entry.get("isSidechain") or entry.get("isMeta"):
        return None
    content = entry["message"]["content"]
    texts = [content] if isinstance(content, str) else [b["text"] for b in content if b["type"] == "text"]
    text = REMINDER.sub("", "\n".join(texts)).strip()
    at = datetime.fromisoformat(entry["timestamp"]).timestamp()
    return ("Factory" if FROM_FACTORY.match(text) else "You", Message(at, text)) if text else None


def conversation(logs: Path, sessions: dict[str, object]) -> list[tuple[str, Message]]:
    """Everything said in these sessions, oldest first. The names are roles; a review's agent is the Reviewer."""
    found = []
    for session, role in {s: role for role, s in sessions.items() if isinstance(s, str)}.items():
        for path in _logs_of(logs, session):
            try:
                lines = path.read_bytes().splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    turn = _turn(line)
                except BAD:
                    continue
                if turn:
                    found.append(("Reviewer", turn[1]) if turn[0] == "Agent" and role == "review" else turn)
    return sorted(found, key=lambda turn: turn[1].at)
