"""What the factory delivered and what it cost, from the supervisor's event log.

    python3 -B -m factory.metrics --config factory.toml --days 30
"""

import argparse
import json
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from factory.config import load_config
from factory.driver import is_draft

EXPECTED = ("ready", "merged")
OUTCOMES = {"merged and closed": "merged", "closed without a merge": "closed"}


@dataclass
class TicketStats:
    outcome: str = "open"
    runs: int = 0
    failed_runs: int = 0
    requests: int = 0
    cost_usd: float = 0.0
    awake_minutes: float = 0.0
    interventions: int = 0
    restarts: int = 0


def tally(events: list[dict]) -> dict[str, TicketStats]:
    tickets: dict[str, TicketStats] = defaultdict(TicketStats)
    for e in events:
        if is_draft(e["key"]):
            continue
        t = tickets[e["key"]]
        kind = e["kind"]
        if kind == "wake":
            t.runs += 1
            t.failed_runs += not e["ok"]
            t.requests += e.get("requests") or 0
            t.cost_usd += e.get("cost_usd") or 0
            t.awake_minutes += e["seconds"] / 60
        elif kind == "prompt" or (kind == "flag" and e.get("topic") not in EXPECTED):
            t.interventions += 1
        elif kind == "restart":
            t.restarts += 1
        elif kind == "retire":
            t.outcome = OUTCOMES.get(e["reason"], e["reason"])
        elif kind == "stop":
            t.outcome = "stopped"
        elif kind == "start":
            t.outcome = "open"
    return dict(tickets)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report what the factory delivered and what it cost.")
    parser.add_argument("--config", default="factory.toml")
    parser.add_argument("--days", type=float, default=30)
    args = parser.parse_args(argv)
    path = Path(load_config(args.config)["supervisor"]["state_dir"]) / "events.jsonl"
    since = time.time() - args.days * 86400
    lines = path.read_text().splitlines() if path.exists() else []
    tickets = tally([e for e in map(json.loads, lines) if e["at"] >= since])
    print("ticket\toutcome\truns\tfailed\trequests\tcost_usd\tawake_min\tinterventions\trestarts")
    for key, t in sorted(tickets.items()):
        print(f"{key}\t{t.outcome}\t{t.runs}\t{t.failed_runs}\t{t.requests}\t{t.cost_usd:.2f}\t"
              f"{t.awake_minutes:.0f}\t{t.interventions}\t{t.restarts}")
    ended = [t for t in tickets.values() if t.outcome != "open"]
    merged = [t for t in ended if t.outcome == "merged"]
    if ended:
        print(f"merged: {len(merged)} of {len(ended)} finished tickets ({100 * len(merged) // len(ended)}%)")
    if merged:
        print(f"per merged ticket: {sum(t.requests for t in merged) / len(merged):.0f} requests, "
              f"{sum(t.interventions for t in merged) / len(merged):.1f} interventions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
