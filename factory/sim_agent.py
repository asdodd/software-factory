"""Stands in for Claude in factory.board_sim. It thinks nothing and calls no model.

    sim_agent.py <folder> <seconds per step> <key> <session> <prompt>

It moves the ticket's STATE.md through the stages a real agent would, and says
what it is doing in a session log that the board reads.
"""

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

STAGES = {
    "plan": "I read the ticket and the code it names. The plan is short, so I'm starting on it.",
    "build": "I'm making the change now, and writing a test that fails without it.",
    "test": "The new test passes. I'm running the full suite.",
    "publish": "The gates pass, so I'm opening the MR.",
}
FIXES = {
    "pipeline": "CI failed on a lint error. I fixed it and pushed again.",
    "conflict": "The target branch moved. I rebased and kept both changes.",
    "findings": "The review found a missing null check. I added it with a test.",
    "comment": "A reviewer left a comment. I made the change they asked for.",
    "merged": "One MR was merged. I checked that the others still work with it.",
    "cleanup": "It's merged. I listed what is left to clean up.",
    "ticket": "The ticket was edited. I compared it with my copy and updated the change.",
}


class Stopped(Exception):
    pass


def say(root: Path, session: str, text: str, who: str = "assistant") -> None:
    path = root / "claude" / "projects" / "sim" / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "type": who,
        "timestamp": datetime.now(UTC).isoformat(),
        "message": {"content": [{"type": "text", "text": text}]},
    }
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")


def did(root: Path, session: str, description: str) -> None:
    """A tool call, as the log holds it."""
    call = {"type": "tool_use", "name": "Bash", "input": {"description": description}}
    entry = {"type": "assistant", "timestamp": datetime.now(UTC).isoformat(), "message": {"content": [call]}}
    with open(root / "claude" / "projects" / "sim" / f"{session}.jsonl", "a") as f:
        f.write(json.dumps(entry) + "\n")


def write_state(folder: Path, stage: str, following: str, waiting: str = "nothing") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "STATE.md").write_text(f"# state\n\nStage: {stage}\nNext: {following}\nWaiting on: {waiting}\n")


class Agent:
    def __init__(self, root: Path, pace: float, key: str, session: str, prompt: str):
        self.root, self.pace, self.session, self.prompt = root, pace, session, prompt
        self.folder = root / "tickets" / key
        self.events = [json.loads(line) for line in prompt.splitlines() if line.startswith("{")]
        self.steps = 0

    def step(self, text: str) -> None:
        say(self.root, self.session, text)
        did(self.root, self.session, "Read the files")
        did(self.root, self.session, "Run the tests")
        self.steps += 1
        until = time.time() + self.pace
        while time.time() < until:
            if (self.root / "stop").exists() or os.getppid() == 1:
                raise Stopped
            time.sleep(0.05)

    def following(self) -> str:
        path = self.folder / "STATE.md"
        lines = path.read_text().splitlines() if path.exists() else []
        return next((line.removeprefix("Next: ") for line in lines if line.startswith("Next: ")), "plan")

    def reviewed(self) -> list[dict]:
        """The head of each of the ticket's MRs, as a reviewer reads it from the clone."""
        tracker = self.root / "tracker.json"
        if not tracker.exists():
            return []
        mrs = json.loads(tracker.read_text())["tickets"].get(self.folder.name, {}).get("mrs", [])
        return [{"repo": mr["repo"], "commit": mr["sha"]} for mr in mrs]

    def review(self) -> None:
        self.step("I'm reading the diff against the ticket.")
        say(self.root, self.session, "I found one thing: a missing null check.")
        finding = {
            "severity": "minor",
            "file": "invoice.py",
            "line": 5,
            "issue": "A missing country raises a KeyError.",
            "fix": "Check for it first.",
        }
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.folder / "REVIEW.md", "a") as review:
            block = {"verdict": "approve", "reviewed": self.reviewed(), "findings": [finding]}
            review.write(json.dumps(block) + "\n")
        write_state(self.folder, "review (pass)", "respond")

    def respond(self) -> None:
        kinds = [e["kind"] for e in self.events]
        for kind in FIXES:
            if kind in kinds:
                self.step(FIXES[kind])
        if "cleanup" in kinds:
            left = "- Turn off the old_login flag in staging. Nothing reads it now.\n"
            nothing = (self.folder / "nothing-to-do").exists()
            (self.folder / "CLEANUP.md").write_text("Nothing\n" if nothing else left)
            write_state(self.folder, "maintain (pass)", "done")
            return
        (self.folder / "pushed").touch()
        say(self.root, self.session, "I pushed to the MR. It's waiting for a person to review it.")
        write_state(self.folder, "respond (pass)", "respond", "MR review")

    def build(self, first: str) -> None:
        stages = list(STAGES)
        for stage in stages[stages.index(first) :]:
            write_state(self.folder, f"{stage} (running)", stage)
            self.step(STAGES[stage])
        (self.folder / "pushed").touch()
        write_state(self.folder, "publish (pass)", "review")

    def work(self) -> int:
        broken = self.folder / "broken"
        asked = [e["text"] for e in self.events if e.get("from_person")]
        if broken.exists() and not asked:
            self.step("The build fails before my change: the compiler is missing.")
            return 3
        broken.unlink(missing_ok=True)
        if asked:
            self.step(f'I got your message, "{asked[-1]}". I\'m on it.')
        following = self.following()
        if following in STAGES:
            self.build(following)
        else:
            self.respond()
        return 0

    def run(self) -> int:
        if self.prompt.startswith("Factory stop"):
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / "handoff.json").write_text('{"now": "stopped by the supervisor"}\n')
            return 0
        say(self.root, self.session, self.prompt, "user")
        code = 0
        if "Factory review for" in self.prompt:
            self.review()
        else:
            code = self.work()
        print(json.dumps({"session_id": self.session, "num_turns": self.steps, "total_cost_usd": 0}))
        return code


def main() -> int:
    root, pace, key, session, prompt = sys.argv[1:]
    try:
        return Agent(Path(root), float(pace), key, session, prompt).run()
    except Stopped:
        return 1


if __name__ == "__main__":
    sys.exit(main())
