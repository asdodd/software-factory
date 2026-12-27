"""Stands in for the agent CLI: does its role's work in one run, or misbehaves on request.

fake_agent.py <workspace> <mode file> <key> <new|resume> <session> <model> <prompt>
"""

import json
import os
import sys
import time
from pathlib import Path


def state(stage: str, following: str, waiting: str) -> str:
    return f"# state\n\nStage: {stage} (pass)\nNext: {following}\nWaiting on: {waiting}\n\n## Log\n"


def main() -> int:
    workspace, mode_file, key, how, session, model, prompt = sys.argv[1:]
    folder = Path(workspace) / "tickets" / key
    path = folder / "STATE.md"
    text = path.read_text() if path.exists() else ""
    stage = next((x.split(": ")[1] for x in text.splitlines() if x.startswith("Next: ")), "")
    role = "review" if "Factory review for" in prompt else "work"
    kept = next((x for x in text.splitlines() if x.startswith("Difficulty:")), "")
    with open(Path(workspace) / "calls.jsonl", "a") as f:
        call = {
            "how": how,
            "session": session,
            "model": model,
            "stage": stage,
            "role": role,
            "prompt": prompt,
            "factory_run": os.environ.get("FACTORY_RUN"),
        }
        f.write(json.dumps(call) + "\n")
    folder.mkdir(parents=True, exist_ok=True)
    if prompt.startswith("Factory stop"):
        (folder / "handoff.json").write_text('{"now": "stopped by the supervisor"}')
        return 0
    mode = Path(mode_file).read_text().strip()
    if mode == "rate-limit":
        print("API Error: 429 rate_limit_error", file=sys.stderr)
        return 1
    if mode == "crash":
        return 3
    if mode == "soft-error":
        print(json.dumps({"session_id": session, "is_error": True}))
        return 0
    if mode == "hang":
        time.sleep(60)
    events = [json.loads(x) for x in prompt.splitlines() if x.startswith("{")]
    approved = any(e["from_person"] and e["kind"] == "comment" for e in events)
    if mode == "silent":
        pass
    elif role == "review" and mode in ("major", "minor"):
        (folder / "REVIEW.md").write_text(
            '{"verdict": "%s", "findings": [{}]}' % ("changes_needed" if mode == "major" else "approve")
        )
        path.write_text(state("review", "respond", "nothing"))
    elif role == "review" and mode in ("prose", "forgetful"):
        said = "changes_needed\n- blocking, spec: wrong" if mode == "prose" else "approve\n- minor, standards: a name"
        with open(folder / "REVIEW.md", "a") as review:
            review.write(f"Verdict: {said}\n")
        if mode == "prose":
            path.write_text(state("review", "respond", "MR review"))
    elif role == "work" and mode == "forgetful" and any(e["kind"] == "findings" for e in events):
        path.write_text(state("respond", "respond", "MR review"))
    elif role == "work" and stage == "respond" and mode in ("major", "minor", "prose"):
        path.write_text(state("respond", "review", "nothing"))
    elif role == "review":
        path.write_text(state("review", "respond", "MR review" if mode == "clean" else "nothing"))
    elif mode == "rework" and any(e["kind"] == "conflict" for e in events):
        path.write_text(state("respond", "review", "nothing"))
    elif mode == "plan" and not approved:
        path.write_text(state("plan", "build", "plan approval"))
    elif mode == "short" and stage != "build":
        path.write_text(state("plan", "build", "nothing"))
    elif stage == "respond":
        path.write_text(state("respond", "respond", "MR review"))
    else:
        path.write_text(state("publish", "review", "nothing"))
    wrote = path.read_text() if path.exists() else ""
    if kept and "Difficulty:" not in wrote:
        path.write_text(wrote.replace("\n\n## Log", f"\n{kept}\n\n## Log"))
    print(json.dumps({"session_id": session, "num_turns": 4, "total_cost_usd": 0.5}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
