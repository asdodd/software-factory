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
STEP_CHARS = 200
LOGS_KEPT = 256
CODEX_CALLS = ("function_call", "custom_tool_call", "local_shell_call", "web_search_call", "tool_search_call")
PATCHED = re.compile(r"\*\*\* (?:Add|Update|Delete) File: ([^\n\"\\]+)")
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
    """Something written, or a step: the short description of a tool call, never what it was given or returned."""

    at: float
    text: str
    step: bool = False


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


def _at(entry: dict) -> float:
    return datetime.fromisoformat(entry["timestamp"]).timestamp()


def _step(at: float, text: object) -> Message:
    lines = str(text).strip().splitlines()
    return Message(at, lines[0][:STEP_CHARS] if lines else "A step", True)


def _claude_step(at: float, call: dict) -> Message:
    given = call["input"]
    file = given.get("file_path")
    return _step(at, given.get("description") or call["name"] + (f" {Path(file).name}" if file else ""))


def _codex_step(entry: dict) -> Message | None:
    """Codex gives a call no description, so it is its tool's name, and for a patch the files it changes."""
    call = entry["payload"]
    if call["type"] not in CODEX_CALLS:
        return None
    name = call.get("name") or call["type"].removesuffix("_call")
    if name == "apply_patch":
        files = PATCHED.findall(str(call.get("input") or call.get("arguments")))
        name = f"{name} {', '.join(dict.fromkeys(Path(file.strip()).name for file in files))}"
    return _step(_at(entry), name)


def _claude_turns(entry: dict) -> list[Message]:
    """What one line of the agent's holds, in order: what it wrote, and a step for each tool call."""
    at, found, texts = _at(entry), [], []
    for block in [*entry["message"]["content"], {"type": "end"}]:
        if block["type"] == "text":
            texts.append(block["text"])
            continue
        if text := "\n".join(texts).strip():
            found.append(Message(at, text))
        texts = []
        if block["type"] == "tool_use":
            found.append(_claude_step(at, block))
    return found


def _act(line: bytes) -> Message | None:
    """What the agent did in this line: its last step, or what it wrote."""
    entry = json.loads(line)
    if entry["type"] == "response_item":
        return _codex_step(entry) or _message(line)
    if entry["type"] != "assistant" or entry.get("isSidechain"):
        return None
    steps = [turn for turn in _claude_turns(entry) if turn.step]
    return steps[-1] if steps else _message(line)


@lru_cache(maxsize=256)
def _last(path: Path, size: int, changed: int, read: Callable[[bytes], Message | None]) -> Message | None:
    """The last message in the log's tail. Size and change time are there so that a log is read once per change."""
    with open(path, "rb") as f:
        f.seek(max(0, size - TAIL))
        lines = f.read().splitlines()
    for line in reversed(lines):
        if b'"assistant"' not in line and b'_call"' not in line:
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


def touched(logs: Path, session: object) -> float:
    """When this session's log last grew, or 0 when it has none here."""
    found = _logs_of(logs, session) if isinstance(session, str) else []
    return max((_try_mtime(path) for path in found), default=0)


def _try_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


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


def _turns(line: bytes) -> list[tuple[str, Message]]:
    """(who, message) for what a person, the factory or the agent said, and for the agent's steps."""
    entry = json.loads(line)
    if entry["type"] == "response_item":
        if step := _codex_step(entry):
            return [("Agent", step)]
        turn = _codex_turn(entry)
        return [turn] if turn else []
    if entry["type"] == "assistant":
        return [] if entry.get("isSidechain") else [("Agent", turn) for turn in _claude_turns(entry)]
    if entry["type"] != "user" or entry.get("isSidechain") or entry.get("isMeta"):
        return []
    content = entry["message"]["content"]
    texts = [content] if isinstance(content, str) else [b["text"] for b in content if b["type"] == "text"]
    text = REMINDER.sub("", "\n".join(texts)).strip()
    at = _at(entry)
    return [("Factory" if FROM_FACTORY.match(text) else "You", Message(at, text))] if text else []


_read: dict[Path, tuple[tuple[int, int], list[tuple[str, Message]]]] = {}


def _whole(path: Path) -> list[tuple[str, Message]]:
    """All the turns in a log. It is read again only when its size or change time differs."""
    stat = path.stat()
    mark = stat.st_size, stat.st_mtime_ns
    kept = _read.get(path)
    if kept and kept[0] == mark:
        return kept[1]
    found = []
    for line in path.read_bytes().splitlines():
        try:
            found += _turns(line)
        except BAD:
            continue
    _read.pop(path, None)
    _read[path] = mark, found
    for old in list(_read)[:-LOGS_KEPT]:
        _read.pop(old, None)
    return found


def conversation(
    logs: Path, sessions: dict[str, object], earlier: Iterable[tuple[str, str]] = ()
) -> list[tuple[str, Message]]:
    """Everything said and done in these sessions, oldest first.

    The names are roles, and earlier holds (role, session) of sessions the ticket had before. A review's agent is
    the Reviewer. A log that begins with a copy of another's lines adds only what is new.
    """
    roles = {session: role for role, session in [*earlier, *sessions.items()] if isinstance(session, str)}
    found: list[tuple[str, Message]] = []
    seen: set[tuple[str, Message]] = set()
    for session, role in roles.items():
        for path in _logs_of(logs, session):
            try:
                turns = _whole(path)
            except OSError:
                continue
            found += [
                ("Reviewer", turn[1]) if turn[0] == "Agent" and role == "review" else turn
                for turn in turns
                if turn not in seen
            ]
            seen.update(turns)
    return sorted(found, key=lambda turn: turn[1].at)
