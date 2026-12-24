"""Claude Code UserPromptSubmit hook: notice when a person types in a tracked conversation.

Reads the hook's JSON on stdin. Refreshes the ticket's heartbeat and, when the
factory was driving, takes the ticket back. What it prints is added to the
conversation. It calls no model and no tracker, and ignores the factory's own runs.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from factory import inbox
from factory.config import load_config
from factory.driver import awake, find, take_back
from factory.store import read_record, update_record

FACTORY_RUN = "FACTORY_RUN"
KIT = Path(__file__).parent.parent


def notes(state_dir: Path, key: str, session: str) -> list[str]:
    said = []
    if take_back(state_dir, key):
        said.append(
            f"{key} was handed to the factory. The person typing here took it back, so tell them. The factory "
            f"may have moved it on: read tickets/{key}/STATE.md, handoff.json and the branch before you act. "
            "Handing it over again needs their yes."
        )
    run = awake(state_dir, key)
    if run:
        said.append(
            f"The factory's {run['role']} agent is still in the middle of a run on {key}. Tell the person, and "
            f"change nothing until `python3 -B -m factory.supervisor takeback {key} --wait` returns."
        )
    now = time.time()
    told = read_record(state_dir, key).get("told", 0)
    kinds = sorted({e["kind"] for _, e in inbox.pending(state_dir, key) if e["received"] > told})
    if kinds:
        said.append(f"News on {key}: {', '.join(kinds)}. Read it with `python3 -B -m factory.supervisor news {key}`.")
    update_record(state_dir, key, lambda r: r.update(heartbeat=now, told=now, chat=session))
    return said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Claude Code UserPromptSubmit hook for tracked conversations.")
    parser.add_argument("--config", type=Path, default=KIT / "factory.toml")
    args = parser.parse_args(argv)
    if os.environ.get(FACTORY_RUN) or not args.config.exists():
        return 0
    state_dir = KIT / load_config(args.config)["supervisor"]["state_dir"]
    session = json.load(sys.stdin).get("session_id")
    key = find(state_dir, session) if session else None
    for line in notes(state_dir, key, session) if key else []:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
