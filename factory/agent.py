"""Run one ticket's agent: linger asleep, wake when its inbox has events.

The model is called only on a wake. Waiting is a file check, so a sleeping
agent costs no requests. At most max_agents agents are awake at once across
the box: a wake must hold one of max_agents lock files. Each wake resumes the
ticket's saved session; if there is none, or resuming fails, a fresh session
rebuilds from tickets/<KEY>/STATE.md and handoff.json.
"""

import argparse
import fcntl
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from factory import inbox
from factory.supervisor import load_config, read_record, touch_heartbeat, write_record

DEFAULT_AGENT = {
    "first": ["claude", "-p", "{prompt}", "--output-format", "json"],
    "resume": ["claude", "--resume", "{session}", "-p", "{prompt}", "--output-format", "json"],
    "session_field": "session_id",
    "prompt": "Factory wake for {key}. New events, oldest first:\n{events}\nContinue the ticket: /factory-step next {key}",
    "rebuild": "Your earlier session for {key} is gone. Rebuild from tickets/{key}/STATE.md and tickets/{key}/handoff.json before acting.",
    "sleep_seconds": 30,
    "heartbeat_seconds": 60,
}


def acquire_slot(slots_dir: Path, count: int):
    slots_dir.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        f = open(slots_dir / f"{i}.lock", "w")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            f.close()
    return None


class Runner:
    def __init__(self, key: str, state_dir: str | Path, max_agents: int, agent: dict):
        self.key = key
        self.state = Path(state_dir)
        self.max_agents = max_agents
        self.agent = {**DEFAULT_AGENT, **agent}
        self.last_beat = 0.0

    def _run(self, template: list[str], prompt: str, session: str = "") -> subprocess.CompletedProcess:
        cmd = [part.replace("{key}", self.key).replace("{session}", session).replace("{prompt}", prompt)
               for part in template]
        stop = threading.Event()

        def beat():
            while not stop.wait(self.agent["heartbeat_seconds"]):
                touch_heartbeat(self.state, self.key)

        t = threading.Thread(target=beat, daemon=True)
        t.start()
        try:
            return subprocess.run(cmd, capture_output=True, text=True)
        finally:
            stop.set()
            t.join()

    def _session_from(self, stdout: str) -> str | None:
        try:
            return json.loads(stdout).get(self.agent["session_field"])
        except (json.JSONDecodeError, AttributeError):
            return None

    def wake(self, events: list[dict]) -> int:
        record = read_record(self.state, self.key)
        lines = "\n".join(f"- [{e['kind']}] {e['text']}" for e in events)
        prompt = self.agent["prompt"].format(key=self.key, events=lines)
        session = record.get("session")
        result = None
        if session:
            result = self._run(self.agent["resume"], prompt, session)
        if result is None or result.returncode != 0:
            rebuild = self.agent["rebuild"].format(key=self.key)
            result = self._run(self.agent["first"], f"{rebuild}\n\n{prompt}")
        new_session = self._session_from(result.stdout)
        record = read_record(self.state, self.key)
        if new_session:
            record["session"] = new_session
        record["last_wake"] = time.time()
        record["last_exit"] = result.returncode
        write_record(self.state, self.key, record)
        return result.returncode

    def _beat(self) -> None:
        now = time.time()
        if now - self.last_beat >= self.agent["heartbeat_seconds"]:
            touch_heartbeat(self.state, self.key, now)
            self.last_beat = now

    def once(self) -> bool:
        self._beat()
        waiting = inbox.pending(self.state, self.key)
        if not waiting:
            return False
        slot = acquire_slot(self.state / "slots", self.max_agents)
        if slot is None:
            return False
        try:
            self.wake([event for _, event in waiting])
            inbox.ack([path for path, _ in waiting])
        finally:
            slot.close()
        return True

    def forever(self) -> None:
        while read_record(self.state, self.key):
            if not self.once():
                time.sleep(self.agent["sleep_seconds"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="factory.toml")
    parser.add_argument("key")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    sup = cfg["supervisor"]
    Runner(args.key, sup["state_dir"], sup["max_agents"], cfg.get("agent", {})).forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
