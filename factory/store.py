"""Files under state_dir that the supervisor and the agent runners share."""

import fcntl
import json
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    tmp.rename(path)


def record_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "sessions" / f"{key}.json"


def cleanup_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "cleanup" / f"{key}.json"


def done_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "done" / f"{key}.json"


@contextmanager
def locked(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def read_record(state_dir: str | Path, key: str) -> dict:
    path = record_path(state_dir, key)
    try:
        record = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise ValueError(f"{path} is damaged: {e}") from e
    if not isinstance(record, dict):
        raise ValueError(f"{path} is damaged: it holds no record")
    return record


def write_record(state_dir: str | Path, key: str, record: dict) -> None:
    path = record_path(state_dir, key)
    with locked(path.with_suffix(".lock")):
        write_atomic(path, json.dumps(record) + "\n")


def update_record(state_dir: str | Path, key: str, change: Callable[[dict], object]) -> dict:
    """Apply change to a record that still exists. A deleted record stays deleted."""
    path = record_path(state_dir, key)
    with locked(path.with_suffix(".lock")):
        record = read_record(state_dir, key)
        if record:
            change(record)
            write_atomic(path, json.dumps(record) + "\n")
        return record


def delete_record(state_dir: str | Path, key: str) -> None:
    path = record_path(state_dir, key)
    with locked(path.with_suffix(".lock")):
        path.unlink(missing_ok=True)


def log_event(state_dir: str | Path, kind: str, key: str, **fields) -> None:
    path = Path(state_dir) / "events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps({"at": time.time(), "kind": kind, "key": key, **fields}) + "\n")
