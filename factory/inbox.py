"""A ticket's inbox: events waiting for its agent, one JSON file each."""

import json
import os
import shutil
import time
from pathlib import Path


def box(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "inbox" / key


def enqueue(state_dir: str | Path, key: str, kind: str, text: str, at: float | None = None) -> None:
    d = box(state_dir, key)
    d.mkdir(parents=True, exist_ok=True)
    at = time.time() if at is None else at
    name = f"{at:020.6f}-{os.getpid()}-{time.monotonic_ns()}.json"
    tmp = d / f".{name}"
    tmp.write_text(json.dumps({"at": at, "kind": kind, "text": text}) + "\n")
    tmp.rename(d / name)


def pending(state_dir: str | Path, key: str) -> list[tuple[Path, dict]]:
    d = box(state_dir, key)
    if not d.exists():
        return []
    return [(p, json.loads(p.read_text())) for p in sorted(d.glob("*.json"))]


def ack(paths: list[Path]) -> None:
    for p in paths:
        p.unlink(missing_ok=True)


def drop(state_dir: str | Path, key: str) -> None:
    shutil.rmtree(box(state_dir, key), ignore_errors=True)
