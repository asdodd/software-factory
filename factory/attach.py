"""Open a ticket's own conversation in this terminal, and let the factory go on after it."""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from factory import env_keys
from factory.agent import DEFAULT_AGENT
from factory.driver import awake, person_drives
from factory.lifecycle import Launcher
from factory.store import read_record
from factory.version import KIT


def _yes(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("", "y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def attach(key: str, cfg: dict, supervisor: Callable[..., int], yes: Callable[[str], bool] = _yes) -> int:
    """Make the person the driver, open the session, and hand the ticket back if they say so."""
    state = KIT / Path(cfg["supervisor"]["state_dir"])
    record = read_record(state, key)
    if not record:
        raise SystemExit(f"The factory doesn't hold {key}")
    session = record.get("sessions", {}).get("work") or record.get("chat")
    if not session:
        raise SystemExit(f"{key} has no conversation yet: its agent hasn't run")
    was_factorys = not person_drives(record)
    if was_factorys and supervisor("takeback", key):
        return 1
    if awake(state, key):
        print(f"{key}'s agent is at work. It writes down where it is first, which can take two minutes.", flush=True)
        launcher = cfg["launcher"]
        Launcher(launcher["start"], launcher["stop"]).stop(key)
        awake(state, key, wait=True)
    command = {**DEFAULT_AGENT, **cfg.get("agent", {})}["attach"]
    sys.stdout.flush()
    theirs = dict(os.environ)
    env_keys.leave_out(theirs, cfg)
    ended = subprocess.run([part.replace("{session}", session) for part in command], cwd=KIT, env=theirs).returncode
    if not was_factorys:
        return ended
    if yes(f"Hand {key} back to the factory? [Y/n] "):
        return supervisor("handoff", key, "--confirmed")
    print(f"{key} is yours now. To hand it back: python3 -m factory supervisor handoff {key} --confirmed")
    return ended
