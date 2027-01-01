"""Try the board on made-up tickets, with nothing real behind it.

    python3 -B -m factory.board_sim                 # a page with tickets in every column
    python3 -B -m factory.board_sim --tickets 40    # a crowded one; 0 for an empty one

The supervisor, the runners and the board are the real ones. Only the tracker
(a JSON file) and Claude (factory/sim_agent.py) are stand-ins, so it calls no
model. The models' limits are your real ones when factory.toml, a Claude API
key or Claude Code says what they are, and made up otherwise; it says which.
Every run starts from the same tickets in a new temporary folder, which holds
the halt flag too, and deletes the folder when it stops.

What you do on the page goes to the supervisor, as on the real board. In the
terminal you play everyone else, with the commands it prints when it starts.
The links open stand-ins for the ticket's and the MR's own pages.
"""

import argparse
import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from collections.abc import Callable
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from html import escape
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import cast

from factory import (
    catalog,
    choosing,
    ci,
    env_keys,
    environments,
    inbox,
    lessons,
    onboard,
    ops,
    plan_run,
    plans,
    profiles,
    recurring,
    setup,
    setup_chat,
    subscription,
    teaching,
    team_look,
    todo,
    workspaces,
)
from factory.agent import DEFAULT_AGENT, MR_REVIEW, Runner, changes
from factory.board import PORT, Sources, add_open_option, make_board
from factory.config import load_config, team_stamp
from factory.driver import DRAFT, PERSON, person_drives
from factory.limits import SUBSCRIPTION, is_subscription, source
from factory.local_server import LocalServer
from factory.mirror import git
from factory.sample_environments import curve
from factory.services import branch_only
from factory.sim_agent import say, write_state
from factory.store import (
    Finished,
    Halt,
    catalog_path,
    cleaned_up,
    environments_dir,
    events_path,
    locked,
    log_event,
    notes_path,
    plans_dir,
    read_record,
    read_usage,
    record_path,
    recurring_tasks_path,
    unread_path,
    write_atomic,
    write_finished,
    write_record,
    write_usage,
    write_watch,
)
from factory.supervisor import load
from factory.tracker import CLAIMED, PRIORITIES, READY, named_repos, one_writer
from factory.trouble import FAILED

KIT = Path(__file__).parent.parent
ASK_MINUTES = 5
ME = "you"
REPOS = ("portal", "billing", "search")
HALTED_REPO = "reports"
SUBCONTRACTOR = "payroll-by-acme"
BRANCHES = {"billing": ["main", "release/2.x"]}
MAX_AGENTS = 3
MAX_TICKETS = 22
CI_STEPS = 3
SLOW_STEPS = 1_000_000
EXPLORE_STEPS = 8
ROUGH = "SIM-901"


def _drawings(part: str, step: str) -> list[dict]:
    """The two diagrams of a simulated ticket, with the names the project's have."""
    ids = {"Export API": "api", "Writer": "writer", "Page": "page"}
    return [
        {
            "kind": "architecture",
            "title": "Parts It Touches",
            "text": f'flowchart LR\n  {ids.get(part, "part")}["{part}"]:::changed --> invoices["Invoices"]',
        },
        {
            "kind": "flow",
            "title": "What Happens",
            "text": f'flowchart LR\n  a("Request") --> b["{step}"]:::new\n  b --> c("Done")',
        },
    ]


DRAFTED = {
    "name": "Customer Exports",
    "description": "Let a customer download their invoices as a file (made up by the simulator).",
    "architecture": (
        "Parts:\n- Export API: one call that returns the rows.\n- Writer: turns rows into CSV.\n"
        "- Page: a button on the portal.\nDecision: CSV only (guess). Left out: scheduled exports."
    ),
    "diagrams": [
        {
            "kind": "architecture",
            "title": "Export Parts",
            "text": (
                'flowchart LR\n  subgraph portal["Portal"]\n    page("Page"):::changed\n  end\n'
                '  subgraph billing["Billing"]\n    api["Export API"]:::new\n    writer["Writer"]:::new\n'
                '    invoices["Invoices"]\n  end\n  page -->|"asks for a file"| api\n  api --> invoices\n'
                "  api --> writer"
            ),
        },
        {
            "kind": "flow",
            "title": "A Download",
            "text": (
                'flowchart TD\n  a("Customer presses Export") --> b{"Any invoices?"}\n'
                '  b -->|"yes"| c["Write them as CSV"]\n  b -->|"no"| d["Say there are none"]'
            ),
        },
    ],
    "tickets": [
        {
            "id": name,
            "title": title,
            "text": text,
            "done": ["A test covers it"],
            "repo": repo,
            "part": part,
            "diagrams": _drawings(part, title),
        }
        for name, title, text, repo, part in (
            ("t1", "Agree the export rows", "Name the fields in `billing/export.py`.", "billing", "Export API"),
            ("t2", "Serve the export rows", "Add the call next to the invoice one.", "billing", "Export API"),
            ("t3", "Write rows as CSV", "A function from rows to text.", "billing", "Writer"),
            ("t4", "Add the Export button", "Put it on the invoice page.", "portal", "Page"),
            ("t5", "Download the file", "The button gets the CSV and saves it.", "portal", "Page"),
        )
    ],
    "links": [["t1", "t2"], ["t1", "t3"], ["t1", "t4"], ["t2", "t5"], ["t3", "t5"], ["t4", "t5"]],
    "questions": [{"question": "Which format does the customer need?", "guess": "CSV."}],
}
SLOW_CASE = "Use the new customer IDs in every service"
TEST_STEPS = ("Set up job", "Check out", "Set up Python", "Install", "Run tests", "Upload coverage", "Complete job")
CHECK_SECONDS = 0.5
REFRESH_SECONDS = 2
JOIN_SECONDS = 15
STOP_AGAIN_SECONDS = 1
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
WORLD_HELP = """Here you play everyone else:
  merge <KEY>            merge every MR and close the ticket; merge <KEY> <repo> merges just that MR
  open <KEY>             open an MR for its branch that has none
  close <KEY>            close the ticket and its MRs without merging
  fail <KEY>             make its CI fail
  conflict <KEY>         make its MRs and branches conflict
  comment <KEY> <text>   comment as a reviewer
  edit <KEY> <title>     change the ticket
  move <KEY> <status>    change its status, such as In Progress
  rank <KEY> <priority>  Highest, High, Medium, Low or Lowest
  release <KEY>          remove its ai-claimed and ai-ready labels
  hide <KEY>             make Jira not answer about it; show <KEY> undoes that
  down [gitlab|agents]   make Jira not answer at all, or GitLab, or make agents unable to start; up undoes that
  down limits            put Jira near its request limit
  delete <KEY>           delete the ticket"""
DOWN = {
    "up": "",
    "down": "Jira",
    "down jira": "Jira",
    "down gitlab": "GitLab",
    "down agents": "Agents",
    "down limits": "Limits",
}
WITH_TEXT = ("comment", "edit", "move", "rank")
APPROVAL = "plan approval"
PLAN = """# Move invoices to the new tax service

## Approach
Send each invoice line to the new service, and keep the old one as a fallback for a week.

## Changes
- billing: call the new service, and round each line instead of the total.

## Risks
- Totals can differ by a cent from old invoices, because the rounding moves to the line.
"""
DONE = (
    ("Show the order number on receipts", "billing", 0.2, True),
    ("Fix the broken help link", "portal", 1, True),
    ("Speed up the customer search", "search", 3, True),
    ("Try a new spell checker", "search", 5, False),
    ("Add tax IDs to invoices", "billing", 12, True),
    ("Remember the chosen language", "portal", 25, True),
    ("Retire the old export page", "portal", 60, True),
)
QUESTION = "an answer: should an expired link show an error, or send a new link?"


@dataclass(frozen=True)
class Case:
    """One starting situation. Without a state, it is a ready ticket nobody has claimed."""

    title: str
    state: tuple[str, str, str] | None = None
    said: str = ""
    minutes: int = 0
    mr: dict | None = None
    also: tuple[tuple[str, dict], ...] = ()
    repo: str = ""
    seen_minutes: int = 0
    quiet_minutes: int = 0
    """How long nothing has happened to it."""
    branch: str = ""
    record: dict = field(default_factory=dict)
    chat_idle: int | None = None
    retry_steps: int = 0
    broken: bool = False
    dead: bool = False
    halted: bool = False
    closed: bool = False
    draft: bool = False
    damaged: bool = False
    waits_for: str = ""
    left: str = ""
    nothing_to_do: bool = False


PRACTICE_TICKETS = 10
CASES: tuple[Case, ...]
CASES = (
    Case("Login page loops after a password reset"),
    Case(
        "Move invoices to the new tax service",
        ("plan (pass)", "build", APPROVAL),
        "The plan is ready. It changes the tax rounding, so I need your approval before I build it.",
        25,
    ),
    Case(
        "Reset links stop working after a day",
        ("plan (pass)", "build", QUESTION),
        "One question before I build: should an expired link show an error, or send a new link?",
        50,
    ),
    Case(
        "Search ignores accents",
        ("respond (pass)", "respond", MR_REVIEW),
        "I handled the review's finding. CI is running on the last push.",
        90,
        {"will": "passed"},
    ),
    Case("Export drops the last row"),
    Case(
        "Rename the billing settings page",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is open.",
        180,
        {"will": "passed", "conflict": True},
    ),
    Case(
        "Upgrade the PDF library",
        ("build (fail)", "build", "nothing"),
        "The build fails before my change: the compiler is missing.",
        60,
        record={"failures": 5, "last_error": "exit code 3"},
        broken=True,
    ),
    Case(
        "Cache the search index",
        ("build (running)", "build", "nothing"),
        "I'm profiling the index build.",
        240,
        record={"restarts": 3},
        dead=True,
    ),
    Case(
        "Show totals in the user's currency",
        ("plan (pass)", "build", "nothing"),
        "I'm about to start building.",
        10,
        record={"failures": 1, "last_error": "rate limited"},
        retry_steps=5,
    ),
    Case(
        "Tidy the signup form",
        ("build (running)", "test", "nothing"),
        "I changed the form's layout. Want me to shorten the labels too?",
        15,
        chat_idle=0,
    ),
    Case(
        "Speed up the nightly report",
        ("plan (pass)", "build", "your choice between two designs"),
        "Both designs work. The first is simpler and the second is faster. Which do you want?",
        200,
        chat_idle=40,
    ),
    Case("Add a search box to the help page"),
    Case(
        "Drop the old payment form",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is open and its CI is running.",
        300,
        {"will": "canceled"},
    ),
    Case(
        "Fix the typo on the pricing page",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is merged. Nothing is left for me to do.",
        400,
        {"state": "merged"},
    ),
    Case(
        "Send employee numbers to payroll",
        ("respond (pass)", "respond", MR_REVIEW),
        "Two MRs are open. I pushed a branch to the subcontractor's repo and opened no MR there.",
        45,
        {"will": "passed"},
        also=(("portal", {}),),
        branch=SUBCONTRACTOR,
    ),
    Case(
        "Accept longer names in payroll",
        ("respond (pass)", "respond", MR_REVIEW),
        "I pushed a branch to the subcontractor's repo and opened no MR.",
        70,
        branch=SUBCONTRACTOR,
    ),
    Case(
        "Use the new customer IDs in every service",
        ("respond (pass)", "respond", MR_REVIEW),
        "Billing is merged. The portal and search MRs can go in now, in either order.",
        150,
        {"state": "merged"},
        also=(("portal", {}), ("search", {})),
        seen_minutes=150,
    ),
    Case("Add a dark theme to every app", also=(("billing", {}), ("portal", {}))),
    Case(
        "Split the checkout page into steps",
        ("respond (pass)", "respond", MR_REVIEW),
        "You asked for a stack, so there are two MRs. The second builds on the first.",
        130,
        {},
        also=(("portal", {}),),
    ),
    Case("Run the search tests in parallel", waits_for="SIM-12"),
    Case(
        "Correct the address in the footer",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is open. I see no CI in this repo.",
        140,
        {"has_ci": False},
        seen_minutes=120,
        record={"major": True, "unreviewed": True},
    ),
    Case(
        "Replace the date picker",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR was closed. I need to know what to change.",
        500,
        {"state": "closed"},
    ),
    Case(
        "Round prices the same way everywhere",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is open. Tell me when CI is done.",
        220,
        {"will": "failed"},
        chat_idle=90,
    ),
    Case(
        "Let admins rename a workspace",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is open and people are reviewing it.",
        260,
        {},
        chat_idle=120,
    ),
    Case(
        "Update the welcome email",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR conflicts with main. Shall I rebase it?",
        280,
        {"conflict": True},
        chat_idle=100,
        seen_minutes=60,
    ),
    Case(
        "Check that the backup alerts work",
        ("build (pass)", "done", "nothing"),
        "The alerts already work, so there is nothing to change.",
        320,
    ),
    Case(
        "Shorten the session timeout",
        ("plan (pass)", "build", "nothing"),
        "I'm about to start building.",
        35,
        halted=True,
    ),
    Case(
        "Move the reports to the new cluster",
        ("plan (pass)", "build", "nothing"),
        "I'm about to start building.",
        55,
        repo=HALTED_REPO,
    ),
    Case(
        "Remove the unused feature flags",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is merged. Nothing is left for me to do.",
        600,
        {"state": "merged"},
        closed=True,
        seen_minutes=30,
        nothing_to_do=True,
    ),
    Case(
        "idea",
        ("plan (running)", "plan", "nothing"),
        "Here are three ways to do it. Shall I write a ticket for the first?",
        5,
        chat_idle=0,
        draft=True,
    ),
    Case(
        "Rotate the signing keys", ("plan (pass)", "build", "nothing"), "I'm about to start building.", 80, damaged=True
    ),
)

CASES += (
    Case(
        "Send pay grades to payroll",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is open. I pushed a branch to the subcontractor's repo and opened no MR there.",
        20,
        {"steps": SLOW_STEPS},
        repo="search",
        branch=SUBCONTRACTOR,
    ),
    Case(
        "Tidy the error pages",
        ("respond (pass)", "respond", MR_REVIEW),
        "The MR is merged. Nothing is left for me to do.",
        90,
        {"state": "merged"},
        repo="billing",
        closed=True,
        seen_minutes=30,
        left="notes.txt",
    ),
    Case(
        "Sort invoices by due date", ("build (pass)", "test", "nothing"), "The build is done.", 150, quiet_minutes=125
    ),
)


GROUPS = {
    "acme/apps": [
        *(["SIM/" + name, False] for name in (*REPOS, SUBCONTRACTOR)),
        ["acme/apps/web/api", False],
        ["acme/apps/mobile/api", False],
        ["acme/apps/maps-by-orbit", False],
        ["acme/apps/old-portal", True],
    ],
    "acme/partners": [["acme/partners/firmware/api", False], ["acme/partners/pos-terminal", False]],
}


def made_up_progress(repo: str, done: int) -> list[dict]:
    """The jobs of a run that is `done` steps in: GitLab's way for search, GitHub's for the other repos."""
    if repo == "search":
        return [{"job": name, "at": at, "of": 4, "step": ""} for at, name in ((2, "unit-tests"), (3, "browser-tests"))]
    at = done % len(TEST_STEPS)
    return [{"job": "test", "at": at + 1, "of": len(TEST_STEPS), "step": TEST_STEPS[at]}]


def made_up_setup(chat: setup_chat.Chat, topic: str = setup_chat.SETTINGS) -> dict:
    said = [one["text"] for one in chat["messages"] if one["who"] == "person"]
    if topic in ("environments", "monitoring"):
        shared = {"region": "eu-west-1", "repo": "portal"}
        return {
            "say": "Proposed a Staging environment. Compare, then save it.",
            "proposals": [{"name": "Staging", "value": {"shared": shared}, "source": "your repos"}],
        }
    if topic == "repos":
        rows = [row for row in chat.get("rows", []) if not row["known"] or row["use"] != "branch"]
        return {
            "say": "Proposed one change. Compare, then press Save Repos.",
            "proposals": (
                [{"name": rows[-1]["path"], "value": "branch", "source": "a contractor's repo"}] if rows else []
            ),
        }
    if not said:
        return {
            "say": (
                "I found your tools, your username and your repos, and they are set. This computer has room for"
                " 4 agents. How many runs in a row may fail before a ticket needs you?"
            ),
            "proposals": [{"name": "supervisor.max_agents", "value": 4, "source": "this computer's cores and memory"}],
        }
    if "launcher" in said[-1].lower():
        return {
            "say": "I can't change the launcher. Only you can, in factory.toml.",
            "proposals": [{"name": "launcher.start", "value": ["true"], "source": "you"}],
        }
    return {
        "say": "Proposed. Compare the old and new values, then press Save Settings.",
        "proposals": [{"name": "supervisor.max_failures", "value": said[-1], "source": "your answer"}],
    }


def make_site(tracker: Path) -> LocalServer:
    """Stands in for the pages of Jira and GitLab that the board links to."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            tickets = json.loads(tracker.read_text())["tickets"]
            kind, _, name = self.path.strip("/").partition("/")
            head, lines = f"No such page: {name}", []
            for key, ticket in tickets.items():
                if kind == "tickets" and name == key:
                    head = f"{key}: {ticket['title']}"
                    lines = [f"Status: {ticket['status']}", f"Labels: {', '.join(ticket['labels'])}"]
                    lines += [f"{c['author']}: {c['text']}" for c in ticket["comments"]]
                for mr in ticket.get("mrs", []) if kind == "mrs" else []:
                    if name == f"{mr['repo']}/{mr['number']}":
                        head = f"{mr['repo']} MR {mr['number']}: {ticket['title']}"
                        run = mr["ci"] or {"queued": False, "status": "none"}
                        status = "in queue" if run["queued"] else run["status"]
                        lines = [f"State: {mr['state']}", f"CI: {status}", f"For {key}"]
                for branch in ticket.get("branches", []) if kind == "branches" else []:
                    if name == f"{branch['repo']}/{branch['name']}":
                        head, lines = f"{branch['repo']} branch {branch['name']}", [f"For {key}"]
            page = (
                f'<!DOCTYPE html><meta charset="utf-8"><title>{escape(head)}</title><h1>{escape(head)}</h1>'
                + "".join(f"<p>{escape(line)}</p>" for line in lines)
                + "<p><em>A stand-in page from factory.board_sim.</em></p>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, format: str, *args: object) -> None:
            """Keep page views out of the terminal."""

    return LocalServer(("127.0.0.1", 0), Handler)


MODELS: tuple[tuple[str, str, list[str]], ...] = (
    ("claude-fable-5-2", "Fable 5.2", ["low", "medium", "high", "xhigh", "max"]),
    ("claude-opus-5-5", "Opus 5.5", ["low", "medium", "high", "xhigh", "max"]),
    ("claude-sonnet-5-5", "Sonnet 5.5", ["low", "medium", "high"]),
    ("gpt-luna", "GPT Luna", ["low", "medium", "high", "xhigh"]),
    ("claude-haiku-5-5", "Haiku 5.5", []),
)


def config_text(root: Path, pace: float, claim: str, max_tickets: int, limits: dict) -> str:
    agent = [
        sys.executable,
        "-B",
        "-P",
        str(KIT / "factory" / "sim_agent.py"),
        str(root),
        str(pace),
        "{key}",
        "{session}",
        "{prompt}",
    ]
    stand_in = [sys.executable, "-B", "-P", str(KIT / "factory" / "sim_terminal.py"), "--resume", "{session}"]
    sections: dict[str, dict] = {
        "supervisor": {
            "state_dir": str(root / "state"),
            "control_dir": str(root / "control"),
            "poll_minutes": 0,
            "conflict_minutes": 0,
            "max_agents": MAX_AGENTS,
            "max_tickets": max_tickets,
            "claim": claim,
            "finish_merged": False,
        },
        "scope": {"mode": "mine", "user": ME, "projects": ["SIM"], "repos": [*REPOS, HALTED_REPO, SUBCONTRACTOR]},
        "tickets": {"kind": "file", "path": str(root / "tracker.json")},
        "code": {"branch_only": [SUBCONTRACTOR]},
        "code.targets": {"billing": list(BRANCHES["billing"])},
        "code.projects": {name: f"SIM/{name}" for name in (*REPOS, HALTED_REPO, SUBCONTRACTOR)},
        "limits": {name: value for name, value in limits.items() if name != "models"},
        "limits.models": limits.get("models", {}),
        "launcher": {"start": ["true"], "stop": ["true"]},
        "agent.models": {"work": MODELS[1][0], "review": MODELS[2][0]},
        "agent.efforts": {"work": "high", "review": "medium"},
        "agent.choose": {"ranking": [model for model, *_ in MODELS[:3]]},
        "agent": {
            "first": agent,
            "resume": agent,
            "suggest": [*stand_in, "-p", "{prompt}"],
            "attach": stand_in,
            "ops_resume": [*stand_in, "-p", "{prompt}"],
            "model_args": [],
            "tickets_dir": str(root / "tickets"),
            "quiet_minutes": 0,
            "heartbeat_seconds": 5,
            "checkpoint_seconds": 10,
        },
    }
    return "\n".join(
        f"[{name}]\n"
        + "".join(f"{k if k.isidentifier() else json.dumps(k)} = {json.dumps(v)}\n" for k, v in values.items())
        for name, values in sections.items()
    )


def made_up_limits(root: Path, by: str) -> dict:
    return {
        "by": by,
        "command": ["cat", str(root / "provider.json")],
        "models": {"claude-opus-5-5": "Opus 5.5", "claude-sonnet-5-5": "Sonnet 5.5", "gpt-luna": "GPT Luna"},
    }


TAX_ANSWER = """---
title: How tax rates are read
repos: billing
topic: Data
---

## In short

Billing reads each country's rate once a day, and keeps it (all made up).
"""

LESSON_ANSWER = """---
title: How sign-in works
repos: portal, billing
topic: Security
---

## In short

The portal asks for an email and a password, and keeps a session in a cookie (all made up).

## Architecture

This goes from the outside in.

### Across the repos

```mermaid
flowchart LR
  portal -- "who is this?" --> billing
```

### Inside portal

```mermaid
flowchart LR
  page["sign-in page"] --> handler["sign_in()"]
  handler --> users[("users table")]
  handler --> sessions[("sessions table")]
```

## Flow

```mermaid
sequenceDiagram
  participant P as Person
  participant H as sign_in()
  participant D as Database
  P->>H: email and password
  H->>D: look up the user
  D-->>H: the stored hash
  H-->>P: a session cookie, or a refusal
```

1. `sign_in()` in `auth.py` looks the user up by email.
2. It compares the password with the stored hash, and starts a session.

## Where to start reading

- `auth.py`: signing in and out
"""

OPERATIONS_ANSWER = """I went through the checks of Test and Ops, then the logs (all made up).

Ops: the portal logged "ERROR database timeout after 30s, request r-118" ten minutes ago, in /aws/lambda/portal.
The CPU of Portal CPU was high at the same time. I think a slow query holds the database. I am not sure: the keys of
Ops ran out before I could read more.

```json
[{"repo": "portal", "title": "Give the portal's database query a time limit",
  "plan": "The log shows a timeout after 30 s."}]
```"""


def _environment(name: str) -> dict:
    checks: list[dict] = [
        {"kind": "aws-alarms", "name": "Alarms"},
        {"kind": "aws-metric", "name": "Portal CPU", "namespace": "AWS/EC2", "metric": "CPUUtilization", "unit": "%"},
        {"kind": "aws-stacks", "name": "Stacks"},
        {"kind": "aws-instances", "name": "Machines"},
        {"kind": "aws-buckets", "name": "Backups", "buckets": ["sim-backups"], "max_age_hours": 26},
        {"kind": "aws-databases", "name": "Databases"},
    ]
    program = [sys.executable, "-B", str(KIT / "factory" / "sim_aws.py")]
    defaults = {"region": "us-east-1", "profile": name.lower(), "aws": program, "repo": "portal"}
    return {"name": name, "defaults": defaults, "checks": checks}


ENVIRONMENTS = {"environments": {"every_minutes": 0.5, "list": [_environment("Test"), _environment("Ops")]}}


def real_limits(config: Path) -> tuple[dict, Path] | None:
    """(the [limits] settings, where Claude Code's reports are), if anything says what really limits us."""
    cfg = load_config(config) if config.exists() else {}
    settings = cfg.get("limits", {})
    control = Path(cfg["supervisor"]["control_dir"]) if cfg else subscription.CONTROL
    if source(settings):
        return {"every_minutes": ASK_MINUTES, **settings}, control
    if subscription.read(control, time.time(), is_subscription(settings)):
        return {"by": SUBSCRIPTION}, control
    return None


class Simulation:
    def __init__(
        self,
        root: Path,
        tickets: int,
        pace: float,
        site: str,
        claim: str,
        max_tickets: int,
        limits: dict,
        reports: Path | None = None,
    ):
        self.root, self.pace, self.site, self.reports = root, pace, site, reports
        self.config = root / "factory.toml"
        self.config.write_text(config_text(root, pace, claim, max_tickets, limits) + "\n" + setup.toml(ENVIRONMENTS))
        self.state, self.tickets = root / "state", root / "tickets"
        self.tracker = root / "tracker.json"
        self.looking: subprocess.Popen | None = None
        self.supervisor, self.changed = load(str(self.config)), (self.config.stat().st_mtime_ns, 0)
        self.dead: set[str] = set()
        self.began = time.time()
        self.is_down = ""
        self.runners: dict[str, tuple[Runner, threading.Thread]] = {}
        self.typed: queue.Queue[str] = queue.Queue()
        self.closing = threading.Event()
        self.loop = threading.Thread(target=self._loop, daemon=True)
        self._seed(tickets)

    def _seed(self, count: int) -> None:
        now = time.time()
        for repo in (*REPOS, SUBCONTRACTOR):
            ci.learn(self.state, repo, self.pace * CI_STEPS)
        listed = [catalog.Offered(model=m, name=name, source="made up", efforts=efforts) for m, name, efforts in MODELS]
        gone = [catalog.Left(model="claude-opus-5-1", name="Opus 5.1", at=now)]
        write_atomic(catalog_path(self.state), json.dumps(catalog.Catalog(at=now, models=listed, failed={}, left=gone)))
        found: dict[str, dict] = {}
        halted = []
        for i in range(count):
            case = CASES[i % len(CASES)]
            key, repo = f"{DRAFT if case.draft else 'SIM-'}{i + 1}", case.repo or REPOS[i % len(REPOS)]
            planned = [] if case.branch and case.mr is None else [(repo, case.mr or {}), *case.also]
            repos = list(dict.fromkeys([name for name, _ in planned] + ([case.branch] if case.branch else [])))
            status = "To Do" if not case.state else "In Review" if case.state[2] == MR_REVIEW else "In Progress"
            ticket: dict = {
                "repos": repos,
                "assignee": ME,
                "status": status,
                "title": case.title,
                "created": now - (2 * i + 1) * 86400,
                "priority": PRIORITIES[i * 3 % len(PRIORITIES)],
                "text": case.title + (f"\nWaits for: {case.waits_for}" if case.waits_for else ""),
                "comments": [],
                "url": f"{self.site}/tickets/{key}",
                "labels": [READY, CLAIMED] if case.state else [READY],
                "closed": case.closed,
                "merged": case.closed,
                "mrs": [],
            }
            for name, spec in planned if case.mr is not None else []:
                stacked = sum(mr["repo"] == name for mr in ticket["mrs"])
                steps = SLOW_STEPS if case.title == SLOW_CASE else CI_STEPS
                ticket["mrs"].append(self._mr(name, i + 1 + 100 * stacked, now, **{"steps": steps, **spec}))
            if case.branch:
                ticket["branches"] = [
                    {"repo": case.branch, "name": f"ai/{key}", "url": f"{self.site}/branches/{case.branch}/ai/{key}"}
                ]
            if case.state:
                self._track(key, case, case.state, repos, now)
            if case.seen_minutes:
                self._saw(key, ticket, now - case.seen_minutes * 60)
            if case.closed:
                self._leave_clone(key, repo, ticket["mrs"], case.left)
            if case.nothing_to_do:
                (self.tickets / key / "nothing-to-do").touch()
            if case.halted:
                halted.append(key)
            if case.damaged:
                record_path(self.state, key).write_text('{"key": ')
            if not case.draft:
                found[key] = ticket
        self._add_finished(found, now)
        found["SIM-790"] = {
            "repo": REPOS[0],
            "title": "Show the last sign-in on the profile page",
            "text": "Nobody was assigned.",
            "labels": [READY],
            "url": f"{self.site}/tickets/SIM-790",
        }
        self._add_look_alikes(found)
        for key in ("SIM-2", "SIM-21"):
            if key in found:
                self._add_changes(key, found[key]["repos"][0])
        self._add_history(now)
        self._add_numbers(now)
        self._add_operations(now)
        self._add_lesson(now)
        self._add_recurring(now)
        self._add_todos()
        self._add_set_up()
        self._add_unread()
        self._add_branches()
        self._add_plan(now)
        self._add_started_plan(found, now)
        self._save(found)
        self.supervisor.set_halt(Halt(repos=[HALTED_REPO], tickets=halted))

    def _add_look_alikes(self, found: dict[str, dict]) -> None:
        """Tickets somebody else made about problems of the made-up environments, so that Make Ticket finds them."""
        for key, title, status in (
            ("SIM-791", "The nightly jobs machine is down on Test", "To Do"),
            ("SIM-792", "Portal answers with 5xx errors on Ops since the last release", "In Progress"),
        ):
            found[key] = {
                "repo": REPOS[0],
                "title": title,
                "text": title,
                "status": status,
                "url": f"{self.site}/tickets/{key}",
            }

    def _add_finished(self, found: dict[str, dict], now: float) -> None:
        for n, (title, repo, days, merged) in enumerate(DONE, 901):
            key, mr = f"SIM-{n}", self._mr(repo, n, now, state="merged" if merged else "closed", has_ci=False)
            url, priority = f"{self.site}/tickets/{key}", n % len(PRIORITIES)
            found[key] = {
                "repos": [repo],
                "assignee": ME,
                "status": "Done",
                "title": title,
                "text": title,
                "labels": [],
                "comments": [],
                "url": url,
                "closed": True,
                "merged": merged,
                "mrs": [mr],
            }
            write_finished(
                self.state,
                Finished(
                    key=key,
                    at=now - days * 86400,
                    reason="merged and closed" if merged else "closed without a merge",
                    url=url,
                    title=title,
                    priority=PRIORITIES[priority],
                    rank=priority,
                    repos=[repo],
                    branch=f"ai/{key}",
                    mrs={f"{repo} MR {n}": mr["url"]},
                    models=[
                        f"Triage, Plan and Build: {MODELS[1][0]} (high)",
                        f"Review: {MODELS[2][0]} (medium)",
                    ],
                ),
            )
            cleaned_up(self.state, key)

    def _add_history(self, now: float) -> None:
        """Three weeks of tickets that were claimed and merged, for the pages that look back."""
        events: list[dict] = []
        for n in range(30):
            key, merged = f"SIM-{800 + n}", now - (n * 0.7 + 0.1) * 86400
            begun = merged - (1 + n % 5) * 3600
            events.append({"at": begun, "kind": "start", "key": key, "reason": "a person picked it"})
            for after, running in ((5, False), (1560, True), (2280, False)):
                ci = {"at": begun + after, "kind": "ci", "key": key, "running": running, "whole": after == 5}
                events.append(ci)
            if n % 4 == 1:
                events.append({"at": begun + 600, "kind": "flag", "key": key, "topic": "waiting:x", "reason": "Which?"})
            events.append(
                {"at": begun + 1500, "kind": "wake", "key": key, "role": "work", "ok": n % 7 != 2, "seconds": 1400}
            )
            events.append({"at": begun + 2400, "kind": "flag", "key": key, "topic": "ready", "reason": "Ready."})
            events.append({"at": merged, "kind": "retire", "key": key, "reason": "merged and closed"})
        change = ["1a2b3c4 Review: read the ticket before the diff"]
        events.append({"at": now - 7 * 86400, "kind": "kit_change", "key": "-", "commit": "1a2b3c4", "changes": change})
        path = events_path(self.state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in sorted(events, key=lambda e: e["at"])))

    def _add_numbers(self, now: float) -> None:
        """The last day of the environments. The rest comes from real looks, at what `sim_aws` answers."""
        folder = environments_dir(self.state)
        folder.mkdir(parents=True)
        for ago in reversed(range(1, 145)):
            at, of = now - ago * 600, {}
            for name, usual, late in (("Test", 24, 18 < ago < 23), ("Ops", 62, ago < 5)):
                of[f"{name}|Portal CPU|Portal CPU"] = ["ok", {"CPUUtilization %": round(curve(usual, 14, at), 1)}]
                for thing, bad in (
                    ("Alarms|portal-5xx-errors", late),
                    ("Alarms|billing-queue-age", False),
                    ("Stacks|portal", False),
                    ("Machines|portal-web", 60 < ago < 64),
                    ("Backups|sim-backups", name == "Ops" and ago < 30),
                ):
                    of[f"{name}|{thing}"] = ["bad" if bad else "ok", {}]
            with open(folder / f"{time.strftime('%Y-%m-%d', time.gmtime(at))}.jsonl", "a") as log:
                log.write(json.dumps({"at": at, "of": of}) + "\n")

    def _add_operations(self, now: float) -> None:
        """Pasted keys, those of Ops run out, and an agent's finished check."""
        for name, token, age in (("Test", "made-up-token", 1800), ("Ops", "made-up-ops-expired-token", 14_400)):
            values = {"AWS_ACCESS_KEY_ID": "AKIAMADEUPMADEUP", "AWS_SECRET_ACCESS_KEY": "made-up-secret"}
            found = environments.checks(load_config(self.config))
            checks = [(one.kind, one.settings) for one in found if one.environment == name]
            env_keys.save(self.root / "control", name, {**values, "AWS_SESSION_TOKEN": token}, checks, now - age)
        ops.command(self.state, {"do": "start", "text": "Why is the portal slow?"}, now - 900)
        talk = ops.read(self.state)
        assert talk
        ops.add_answer(self.state, talk["id"], 1, *ops.split(OPERATIONS_ANSWER, list(REPOS)), session="sim-ops")

    def _answer_operations(self, now: float) -> None:
        """A stand-in for the agent that checks operations."""
        talk = ops.read(self.state)
        if talk and ops.waits(talk) and now - talk["turns"][-1]["at"] >= self.pace:
            said = "I read the errors of the last three hours again. Nothing new since my last answer (made up)."
            ops.add_answer(self.state, talk["id"], len(talk["turns"]), said, [], "sim-ops")

    def _add_lesson(self, now: float) -> None:
        """Questions already answered, for How Does This Work?"""
        for question, said, ago in (
            ("How are tax rates read?", TAX_ANSWER, 7200),
            ("How does sign-in work?", LESSON_ANSWER, 3600),
        ):
            teaching.command(self.state, {"do": "ask", "question": question}, now - ago)
            job = teaching.next_up(self.state)
            assert job
            read_at = {
                name: {"sha": "0" * 40, "branch": "main", "web": f"https://github.com/example/{name}/blob/"}
                for name in REPOS
            }
            files = {"auth.py": {"repo": REPOS[0], "path": "auth.py", "line": ""}}
            teaching.finish(self.state, job, said, REPOS, now - ago + 100, read_at, files)
            if "auth.py" in said:
                note = teaching.read(self.state, job.note["id"])
                assert note
                teaching.mark(self.state, note["id"], note.get("read", {}), {REPOS[0]: ["auth.py"]})

        write_atomic(notes_path(self.state) / "checked", f"{now}\n")

    def _answer_questions(self, now: float) -> None:
        """A stand-in for the agent that teaches."""
        job = teaching.next_up(self.state)
        if not job:
            return
        turn = job.note["turns"][job.at] if job.kind in (teaching.FOLLOW, teaching.ADD) else None
        first = job.note.get("refresh", job.note["asked"])
        asked = first if turn is None else turn.get("added", turn["asked"])
        if now - asked < self.pace:
            return
        page = f"---\ntitle: A made-up lesson\nrepos: {REPOS[0]}, {REPOS[1]}\ntopic: APIs\n---\n\n## In short\n\n"
        if job.kind == teaching.ASK:
            said = page + "No agent read anything: this is practice."
        elif job.kind == teaching.REFRESH:
            said = page + "This was written again from the code as it is now (made up)."
        elif job.kind == teaching.ADD:
            said = page + "This now holds what the follow-up taught (made up)."
        else:
            said = "A made-up reply to your follow-up."
            if "saved" not in job.note:
                said += f"\n=== PAGE ===\n{page}This was rewritten after a follow-up (made up)."
        teaching.finish(self.state, job, said, REPOS, now)

    def _add_plan(self, now: float) -> None:
        """A plan that is half drawn. Plan This Ticket and Plan All Tickets get `_look_for_plans`' answer."""
        drawn = (
            ("rates", "Read the tax rates from the new service", REPOS[1], 40, 60, "Ask it for each country's rate."),
            ("total", "Use the new rates in the invoice total", REPOS[1], 350, 60, "Round once, at the end."),
            ("page", "Show the tax by country on the portal", REPOS[0], 350, 200, ""),
            ("drop", "Remove the old rate table", REPOS[1], 660, 130, "Nothing reads it after the switch."),
        )
        boxes = [
            plans.Box(id=name, title=title, text=text, done="", repo=repo, x=x, y=y)
            for name, title, repo, x, y, text in drawn
        ]
        links = [["rates", "total"], ["rates", "page"], ["total", "drop"]]
        plan = plans.Plan(id="taxes", name="New Tax Service", at=now, seen=1, boxes=boxes, links=links)
        plans.write(self.root / "control", plan)

    def _add_started_plan(self, found: dict[str, dict], now: float) -> None:
        """A plan whose tickets are at different points. It is paused, so it claims nothing by itself."""
        drawn = {
            "SIM-901": (0, 0),
            "SIM-14": (0, 1),
            "SIM-2": (1, 0),
            "SIM-8": (1, 1),
            "SIM-6": (1, 2),
            "SIM-5": (2, 0),
            "SIM-12": (2, 1),
        }
        if not drawn.keys() <= found.keys():
            return
        boxes = [
            plans.Box(
                id=key.lower().replace("-", ""),
                title=found[key]["title"],
                text="What the ticket says.",
                done="A test covers it",
                repo=found[key]["repos"][0],
                x=40 + 310 * across,
                y=40 + 140 * down,
                ticket=key,
                ready=True,
            )
            for key, (across, down) in drawn.items()
        ]
        waits = {"sim2": ["sim901"], "sim8": ["sim901", "sim14"], "sim6": ["sim14"]}
        waits |= {"sim5": ["sim2", "sim8"], "sim12": ["sim8", "sim6"]}
        links = [[first, then] for then, before in waits.items() for first in before]
        plan = plans.Plan(id="ids", name="Better Invoices", at=now - 1, seen=1, boxes=boxes, links=links, going=False)
        plans.write(self.root / "control", plan)
        self._add_going_plan(found, now)
        self._add_finished_plan(found, now)

    def _add_finished_plan(self, found: dict[str, dict], now: float) -> None:
        """A plan whose tickets are all merged."""
        boxes = [
            plans.Box(
                id=key.lower().replace("-", ""),
                title=found[key]["title"],
                text="What the ticket says.",
                done="A test covers it",
                repo=found[key]["repos"][0],
                x=x,
                y=40,
                ticket=key,
                ready=True,
            )
            for key, x in (("SIM-902", 40), ("SIM-903", 350))
        ]
        links = [["sim902", "sim903"]]
        plan = plans.Plan(id="help", name="Better Help", at=now - 3, seen=1, boxes=boxes, links=links, going=True)
        plans.write(self.root / "control", plan)

    def _add_going_plan(self, found: dict[str, dict], now: float) -> None:
        """A plan that runs: one ticket waits for another, and the ticket tool doesn't list one as ready."""
        boxes = [
            plans.Box(
                id=key.lower().replace("-", ""),
                title=found[key]["title"],
                text="What the ticket says.",
                done="A test covers it",
                repo=REPOS[0],
                x=x,
                y=y,
                ticket=key,
                ready=True,
            )
            for key, x, y in (("SIM-8", 40, 40), ("SIM-790", 350, 40), ("SIM-791", 40, 200))
        ]
        links = [["sim8", "sim790"]]
        plan = plans.Plan(id="nights", name="Quiet Nights", at=now - 2, seen=1, boxes=boxes, links=links, going=True)
        plans.write(self.root / "control", plan)

    def _look_for_plans(self) -> None:
        """Stands in for the agent that explores: no model is asked, and no code is read."""
        for plan in plans.every(self.root / "control"):
            wanted = plans.explored(self.state, plan["id"])
            asked, only, say = wanted.get("asked"), wanted.get("only", []), wanted.get("say", "")
            if not asked or time.time() - asked < EXPLORE_STEPS * self.pace:
                continue
            if wanted.get("draft"):
                if "result" not in wanted:
                    result = plan_run.parse_draft(json.dumps(DRAFTED), [*REPOS])
                    plans.write_explored(self.state, plan["id"], {**wanted, "result": result})
                continue
            files = {box["id"]: f"{box['repo'] or REPOS[0]}/{box['id']}.py" for box in plan["boxes"]}
            others = [box["id"] for box in plan["boxes"] if box["id"] not in only][:1]
            better = [
                {
                    "id": box["id"],
                    "title": box["title"],
                    "text": (
                        f"{box['text']}\n\nChange `{files[box['id']]}`, and the one place that calls it.".strip()
                        + (f"\n\nAsked for: {say}" if say else "")
                    ),
                    "done": ["A test covers it", "The old behavior stays for customers without the flag"],
                    "repo": box["repo"] or REPOS[0],
                    "why": f"`{files[box['id']]}` is the only file that does this today (made up by the simulator).",
                    "diagrams": _drawings("Tax", "Ask the new service"),
                }
                for box in plan["boxes"]
                if box["title"] and (not only or box["id"] in [*only, *others])
            ]
            flag = {
                "id": "new1",
                "title": "Add a flag that turns this on for one customer",
                "text": "Read it in `portal/flags.py`.",
                "done": ["Off by default"],
                "repo": REPOS[0],
                "why": "Every other change of this kind went out behind a flag.",
                "diagrams": _drawings("Flags", "Read the flag"),
            }
            answer = {
                "tickets": [*better, flag],
                "links": [["new1", one] for one in (only or [box["id"] for box in plan["boxes"]])[:1]],
                "questions": ["Which customer gets it first?"],
                "diagrams": DRAFTED["diagrams"],
            }
            found = plan_run.parse(json.dumps(answer), plan, [*REPOS], only, bool(say))
            plans.write_explored(self.state, plan["id"], plan_run.merged(wanted, found, only))

    def _answer_setup(self, now: float) -> None:
        """The made-up agent of Set Up With an Agent, which takes its time as the others do."""
        for topic in setup_chat.TOPICS:
            chat = setup_chat.read(self.state, topic)
            if chat and chat["asked"] and "session" not in chat:
                setup_chat.keep_session(self.state, f"sim-{topic}", topic)
            if chat and chat["asked"] and now - chat["asked"] >= self.pace:
                setup_chat.answer(self.config, json.dumps(made_up_setup(chat, topic)), chat["asked"], topic)

    def _add_todos(self) -> None:
        """What two tickets left for later, in the clones a person would have."""
        for repo, name, ticket, heading, kind in (
            (REPOS[0], "SIM-901_page-the-users", "SIM-901", "Remember the page after a sort", "debt"),
            (REPOS[1], "SIM-902_round-the-tax", "SIM-902", "Round a refund the same way", "bug"),
        ):
            folder = self.root / "repos" / repo / todo.FOLDER
            folder.mkdir(parents=True)
            (self.root / "repos" / repo / "tests").mkdir()
            (self.root / "repos" / repo / "tests" / "test_main.py").write_text("")
            (folder / f"{name}_TODO.md").write_text(
                f"# To-dos: {heading}\n\n- Ticket: [{ticket}]({self.site}/tickets/{ticket})\n"
                f"- Repos: [{repo}]({self.site})\n- MR: branch `ai/{ticket}`\n- Written: 2026-12-01\n\n"
                f"## {heading}\n\n**What to do:** {heading}, in `{repo}`.\n\n**Why it matters:** People notice.\n\n"
                "**Why not in the ticket:** It needs its own tests.\n\n**Where:** `main.py`\n\n"
                f"**Done when:** A test covers it.\n\n**Kind:** {kind}\n"
            )
            self._commit_all(self.root / "repos" / repo)

    def _add_set_up(self) -> None:
        """Two repos that have what an agent needs, so that one can be learned. The other was learned already."""
        needed = (profiles.IN_REPO, "AGENTS.md", "tests/test_main.py", ".github/workflows/ci.yml")
        known = Path(profiles.IN_REPO).with_name(onboard.LEARNED)
        for repo, names in ((REPOS[2], needed), (HALTED_REPO, (*needed, known))):
            clone = self.root / "repos" / repo
            git("init", "-q", clone).check_returncode()
            for name in names:
                (clone / name).parent.mkdir(parents=True, exist_ok=True)
                (clone / name).write_text("Made up.\n")
            self._commit_all(clone)

    def _add_unread(self) -> None:
        """As if the board had been looked at before these arrived, so that they show as new."""
        pages = ("recurring", "todos", "trouble", "fixes")
        empty: dict[str, object] = {name: {"rows": {}, "parts": {}} for name in pages}
        write_atomic(unread_path(self.root / "control"), json.dumps(empty) + "\n")

    def _add_branches(self) -> None:
        """An older release that still gets work, and has less of what an agent needs than main will."""
        for repo, (_, *others) in BRANCHES.items():
            clone = self.root / "repos" / repo
            who = ("-c", f"user.name={ME}", "-c", "user.email=you@example.com", "-c", "commit.gpgsign=false")
            start = git("-C", clone, "symbolic-ref", "--short", "HEAD").stdout.strip()
            for branch in others:
                git("-C", clone, "checkout", "-q", "-b", branch).check_returncode()
                (clone / "AGENTS.md").write_text("The release that customers still run.\n")
                git("-C", clone, "add", "AGENTS.md").check_returncode()
                git("-C", clone, *who, "commit", "-q", "-m", "Say what this is").check_returncode()
                git("-C", clone, "checkout", "-q", start).check_returncode()

    def _commit_all(self, clone: Path) -> None:
        who = ("-c", f"user.name={ME}", "-c", "user.email=you@example.com", "-c", "commit.gpgsign=false")
        git("init", "-q", "-b", "main", clone).check_returncode()
        git("-C", clone, "add", ".").check_returncode()
        git("-C", clone, *who, "commit", "-q", "-m", "Start").check_returncode()

    def _add_recurring(self, now: float) -> None:
        """Tasks on the Recurring page, and what two of them found."""
        tasks = (
            ("debt", "Small debt", "Small refactors worth doing", [REPOS[0]], {"kind": "weekly", "days": [0, 3]}),
            (
                "deps",
                "",
                "Use the research skill on old dependencies",
                [REPOS[1]],
                {"kind": "every", "n": 1, "unit": "weeks"},
            ),
            (
                "docs",
                "Stale docs",
                "Docs that no longer match. Tidy their wording with unslop",
                [*REPOS],
                {"kind": "every", "n": 2, "unit": "days"},
            ),
            (
                "ops",
                "Check Operations",
                "Find the bugs behind the errors in the logs",
                [REPOS[0]],
                {"kind": "every", "n": 1, "unit": "days"},
            ),
        )
        saved = []
        for name, title, ask, repos, schedule in tasks:
            if schedule["kind"] == "weekly":
                schedule = {**schedule, "at": "09:00"}
            saved.append(
                recurring.Task(
                    id=name,
                    name=title,
                    ask=ask,
                    repos=repos,
                    schedule=cast(recurring.Schedule, schedule),
                    since=now,
                    output="suggest",
                    max_open=5,
                    on=name != "deps",
                )
            )
        write_atomic(recurring_tasks_path(self.root / "control"), json.dumps({"tasks": saved}))
        recurring.write_run(self.state, "debt", {"last": now - 3600, "found": 2})
        lessons.add(self.state, "portal-1", "The profile lacks the command for one test.", now - 7200)
        failed = now - 600
        recurring.write_run(
            self.state,
            "docs",
            {"last": now - 86400, "error": "exit code 1", "failed_at": failed, "retry_at": now + 86400},
        )
        for item, title, plan, more in (
            ("5e1f", "Drop the unused helper", "Nothing calls `old_total`. Remove it and its test.", {}),
            (
                "b417",
                "Split the parser",
                "Move reading out of `parse()` so it can be tested.",
                {"branch": "ai/recur-b417", "compare": f"{self.site}/branches/{REPOS[0]}/ai/recur-b417"},
            ),
        ):
            suggestion = recurring.Item(
                id=item, task="debt", repo=REPOS[0], title=title, plan=plan, state="new", at=now - 3600
            )
            suggestion.update(cast(recurring.Item, more))
            recurring.write_item(self.state, suggestion)
        jobs = recurring.Item(
            id="c9a0",
            task="debt",
            repo=REPOS[0],
            title="Restart the nightly jobs machine when it stops",
            plan="nightly-jobs is stopped on Test. Add a check that starts it again.",
            state="new",
            at=now - 1800,
            things=["Test|Machines|nightly-jobs"],
        )
        recurring.write_item(self.state, jobs)
        found = (
            "`ERROR TimeoutError: payment provider did not answer`, 41 times in production since Monday 09:12. "
            "`charge()` in payments.py calls the provider with no retry and drops the order. Keep the order and "
            "retry it once. Fixed when the error stops in the log."
        )
        ops = recurring.Item(
            id="c90a",
            task="ops",
            repo=REPOS[0],
            title="Keep the order when a payment times out",
            plan=found,
            state="new",
            at=now - 1800,
        )
        recurring.write_item(self.state, ops)

    def _leave_clone(self, key: str, repo: str, mrs: list[dict], left: str) -> None:
        """A real clone with its merged branch on a real code host, for Clean Up to work on."""
        host, source = self.root / "host" / f"{repo}.git", self.root / "repos" / repo
        who = ("-c", f"user.name={ME}", "-c", "user.email=you@example.com", "-c", "commit.gpgsign=false")
        if not source.exists():
            git("init", "-q", "--bare", "-b", "main", host).check_returncode()
            git("clone", "-q", host, source).check_returncode()
            git("-C", source, *who, "commit", "-q", "--allow-empty", "-m", "Start").check_returncode()
            git("-C", source, "push", "-q", "origin", "HEAD:main").check_returncode()
        [clone] = workspaces.make(self.root, key, [repo])
        git("-C", clone, *who, "commit", "-q", "--allow-empty", "-m", "The work").check_returncode()
        git("-C", clone, "push", "-q", "origin", "HEAD", "HEAD:main").check_returncode()
        sha = git("-C", clone, "rev-parse", "HEAD").stdout.strip()
        for mr in mrs:
            mr.update(sha=sha, base="main")
        if left:
            (clone / left).write_text("Ask Ann which wording to use.\n")

    def _add_changes(self, key: str, repo: str) -> None:
        """A clone with a commit of its own, for View Changes."""
        clone = self.root / "worktrees" / key / repo
        clone.mkdir(parents=True)
        who = ("-c", f"user.name={ME}", "-c", "user.email=you@example.com", "-c", "commit.gpgsign=false")
        git("init", "-q", "-b", "main", clone).check_returncode()
        (clone / "invoice.py").write_text("def total(lines):\n    return sum(line.price for line in lines)\n")
        git("-C", clone, "add", ".").check_returncode()
        git("-C", clone, *who, "commit", "-q", "-m", "Start").check_returncode()
        git("-C", clone, "update-ref", "refs/remotes/origin/main", "HEAD").check_returncode()
        (clone / "invoice.py").write_text(
            "from tax import rate\n\n\ndef total(lines, country):\n"
            "    return sum(line.price * (1 + rate(country)) for line in lines)\n"
        )
        (clone / "tax.py").write_text(
            'RATES = {"DE": 0.19, "FR": 0.2}\n\n\ndef rate(country):\n    return RATES[country]\n'
        )
        git("-C", clone, "add", ".").check_returncode()
        git("-C", clone, *who, "commit", "-q", "-m", "Use the new tax service").check_returncode()

    def _saw(self, key: str, ticket: dict, since: float) -> None:
        """As if the supervisor had been watching these MRs since then, and had told their agent."""
        write_watch(
            self.state,
            key,
            {
                "url": ticket["url"],
                "title": ticket["title"],
                "mrs": {
                    f"{mr['repo']} MR {mr['number']}": {
                        "sha": mr["sha"],
                        "since": since,
                        "state": mr["state"],
                        "url": mr["url"],
                        "ci": "running",
                        "next_ci": 0,
                        "conflict": mr["conflict"],
                        "next_conflict": 0,
                    }
                    for mr in ticket["mrs"]
                },
            },
        )

    def _track(self, key: str, case: Case, state: tuple[str, str, str], repos: list[str], now: float) -> None:
        session = str(uuid.uuid4())
        write_state(self.tickets / key, *state)
        say(
            self.root,
            session,
            str(DEFAULT_AGENT["prompt"]).format(
                key=key, events=json.dumps({"kind": "start", "author": "factory", "text": "Start it."})
            ),
            "user",
        )
        say(self.root, session, case.said)
        if state[2] == APPROVAL:
            (self.tickets / key / "SPEC.md").write_text(PLAN)
        record = {
            "key": key,
            "repos": repos,
            "started": now - case.minutes * 60,
            "heartbeat": now,
            "reviews": 0 if case.mr is None else 1,
            "last_wake": now - case.quiet_minutes * 60,
            **case.record,
        }
        if case.chat_idle is not None:
            record.update(driver=PERSON, chat=session, heartbeat=now - case.chat_idle * 60)
        else:
            record["sessions"] = {"work": session}
            built = choosing.note(choosing.worked(choosing.TRIAGE, state[1]), choosing.Choice(MODELS[1][0], "high"), {})
            reviewed = choosing.note([choosing.REVIEW], choosing.Choice(MODELS[2][0], "medium"), {})
            record["worked"] = built + (reviewed if record["reviews"] else [])
            if state[2] != "nothing":
                record["waiting"] = state[2]
        if case.dead:
            record.update(heartbeat=now - 3600, restarted=now - 3700)
            self.dead.add(key)
        if case.broken:
            (self.tickets / key / "broken").touch()
        if case.retry_steps:
            record["retry_at"] = time.time() + case.retry_steps * self.pace
            inbox.enqueue(self.state, key, "continue", "The last run ended early. Next: build")
        write_record(self.state, key, record)

    def _mr(
        self,
        repo: str,
        number: int,
        now: float,
        will: str = "passed",
        conflict: bool = False,
        state: str = "open",
        minutes: int = 0,
        has_ci: bool = True,
        steps: int = CI_STEPS,
    ) -> dict:
        run = {"id": uuid.uuid4().hex, "status": "running", "started": now - minutes * 60, "queued": True}
        return {
            "repo": repo,
            "number": number,
            "sha": uuid.uuid4().hex,
            "state": state,
            "conflict": conflict,
            "url": f"{self.site}/mrs/{repo}/{number}",
            "will": will,
            "steps": steps,
            "progress": [],
            "ci": run if has_ci else None,
            "diff": {"invoice.py": list(range(1, 8))},
        }

    def _branch_only(self) -> list[str]:
        return branch_only(load_config(self.config))

    def _load(self) -> dict:
        tickets = json.loads(self.tracker.read_text())["tickets"]
        for ticket in tickets.values():
            if "repos" not in ticket:
                ticket["repos"] = (
                    [ticket["repo"]] if "repo" in ticket else [*(named_repos(ticket.get("text", ""), {}) or ())]
                )
            if not ticket["repos"] and CLAIMED in ticket["labels"]:
                ticket["repos"] = [REPOS[0]]
            ticket.setdefault("mrs", [])
        return tickets

    def _save(self, tickets: dict) -> None:
        down = self.is_down if self.is_down not in ("Agents", "Limits") else ""
        limited = self.is_down == "Limits"
        write_atomic(
            self.tracker,
            json.dumps(
                {"tickets": tickets, "groups": GROUPS, "repo_branches": BRANCHES, "down": down, "limited": limited}
            ),
        )

    def world(self, now: float) -> None:
        """What happens outside the factory: pushes reach their MR, and CI finishes."""
        spent = int((now - self.began) / self.pace)
        write_atomic(
            self.root / "provider.json",
            json.dumps([
                {
                    "model": model,
                    "limits": [
                        {"unit": unit, "left": size - (used + spent * speed) * size // 300 % size, "limit": size}
                        for unit, size in (
                            ("requests", requests),
                            ("input tokens", 2_000_000),
                            ("output tokens", 400_000),
                        )
                    ],
                }
                for model, requests, used, speed in (
                    ("claude-opus-5-5", 300, 90, 5),
                    ("claude-sonnet-5-5", 300, 20, 2),
                    ("gpt-luna", 150, 260, 2),
                    ("claude-haiku-5-5", 300, 40, 9),
                    ("claude-fable-5-2", 150, 10, 1),
                )
            ]),
        )
        if self.reports:
            write_usage(self.root / "control", read_usage(self.reports))
        with one_writer(self.tracker):
            self._pushes_and_ci(now)

    def _pushes_and_ci(self, now: float) -> None:
        tickets = self._load()
        changed = False
        for number, (key, ticket) in enumerate(tickets.items(), 1):
            pushed = self.tickets / key / "pushed"
            if pushed.exists():
                pushed.unlink()
                mrs = [
                    (
                        {**self._mr(mr["repo"], mr["number"], now), "comments": mr.get("comments", [])}
                        if mr["state"] == "open"
                        else mr
                    )
                    for mr in ticket.get("mrs", [])
                ]
                branch_only = self._branch_only()
                ticket["mrs"] = mrs or [
                    self._mr(repo, number, now) for repo in ticket["repos"] if repo not in branch_only
                ]
                there = {one["repo"] for one in (*ticket["mrs"], *ticket.setdefault("branches", []))}
                ticket["branches"] += [
                    {"repo": repo, "name": f"ai/{key}", "url": f"{self.site}/branches/{repo}/ai/{key}"}
                    for repo in ticket["repos"]
                    if repo in branch_only and repo not in there
                ]
                changed = True
            for mr in ticket.get("mrs", []):
                run = mr["ci"]
                if not run:
                    continue
                if run["queued"] and now >= run["started"] + self.pace:
                    run["queued"] = False
                    changed = True
                ends = run["started"] + self.pace * mr["steps"]
                if run["status"] != mr["will"] and now >= ends:
                    run.update(status=mr["will"], finished=ends, detail="lint")
                    changed = True
                going = run["status"] == "running" and not run["queued"]
                jobs = made_up_progress(mr["repo"], int((now - run["started"]) / self.pace) - 1) if going else []
                if mr["progress"] != jobs:
                    mr["progress"] = jobs
                    changed = True
        if changed:
            self._save(tickets)

    def act(self, line: str) -> str:
        """Do what a line typed in the terminal says somebody else did."""
        with one_writer(self.tracker):
            return self._act(line)

    def _act(self, line: str) -> str:
        if line.strip() in DOWN:
            self.is_down = DOWN[line.strip()]
            start = "no-launcher" if self.is_down == "Agents" else "true"
            now = self.config.read_text()
            self.config.write_text(re.sub(r'^start = \["[\w-]+"\]', f'start = ["{start}"]', now, flags=re.MULTILINE))
            self._save(self._load())
            return f"done: {line.strip()}"
        what, _, rest = line.strip().partition(" ")
        key, _, text = rest.strip().partition(" ")
        tickets, text = self._load(), text.strip()
        does = getattr(self, f"_world_{what}", None) if what.isalpha() else None
        if key not in tickets or not does or (what != "merge" and (what in WITH_TEXT) != bool(text)):
            return WORLD_HELP
        problem = does(tickets, key, text)
        if problem:
            return problem
        self._save(tickets)
        return f"done: {line.strip()}"

    def _world_merge(self, tickets: dict, key: str, repo: str) -> str | None:
        ticket = tickets[key]
        chosen = [mr for mr in ticket["mrs"] if mr["state"] == "open" and repo in ("", mr["repo"])]
        if not chosen and (repo or not ticket["mrs"]):
            return f"{key} has no open MR{f' in {repo}' if repo else ''}"
        for mr in chosen:
            mr["state"] = "merged"
        if not repo:
            ticket.update(merged=True, closed=True)
        return None

    def _world_open(self, tickets: dict, key: str, _: str) -> str | None:
        ticket = tickets[key]
        there = {mr["repo"] for mr in ticket["mrs"]}
        repos = [b["repo"] for b in ticket.get("branches", []) if b["repo"] not in there]
        ticket["mrs"] += [self._mr(repo, int(key.rsplit("-", 1)[1]), time.time()) for repo in repos]
        return None if repos else f"{key} has no branch without an MR"

    def _world_close(self, tickets: dict, key: str, _: str) -> None:
        for mr in tickets[key]["mrs"]:
            if mr["state"] == "open":
                mr["state"] = "closed"
        tickets[key]["closed"] = True

    def _world_fail(self, tickets: dict, key: str, _: str) -> str | None:
        mrs = tickets[key]["mrs"]
        for i, mr in enumerate(mrs):
            if mr["state"] == "open":
                mrs[i] = self._mr(mr["repo"], mr["number"], time.time(), will="failed")
                return None
        return f"{key} has no open MR"

    def _world_conflict(self, tickets: dict, key: str, _: str) -> str | None:
        there = {mr["repo"] for mr in tickets[key]["mrs"]}
        opened = [mr for mr in tickets[key]["mrs"] if mr["state"] == "open"]
        opened += [b for b in tickets[key].get("branches", []) if b["repo"] not in there]
        for one in opened:
            one["conflict"] = True
        return None if opened else f"{key} has no open MR or branch"

    def _world_comment(self, tickets: dict, key: str, text: str) -> None:
        tickets[key]["comments"].append({"at": time.time(), "author": "reviewer", "text": text})

    def _world_edit(self, tickets: dict, key: str, text: str) -> None:
        tickets[key].update(title=text, text=text)

    def _world_move(self, tickets: dict, key: str, text: str) -> None:
        tickets[key]["status"] = text

    def _world_rank(self, tickets: dict, key: str, text: str) -> None:
        tickets[key]["priority"] = text

    def _world_hide(self, tickets: dict, key: str, _: str) -> None:
        tickets[key]["unreachable"] = True

    def _world_show(self, tickets: dict, key: str, _: str) -> None:
        tickets[key]["unreachable"] = False

    def _world_release(self, tickets: dict, key: str, _: str) -> None:
        tickets[key]["labels"] = [x for x in tickets[key]["labels"] if x not in (READY, CLAIMED)]

    def _world_delete(self, tickets: dict, key: str, _: str) -> None:
        del tickets[key]

    @staticmethod
    def _factory_runs(record: dict) -> bool:
        return not (record.get("stopped") or record.get("halted") or person_drives(record))

    def _drive(self, runner: Runner) -> None:
        while not runner.stopping:
            record = read_record(self.state, runner.key)
            if not record or not self._factory_runs(record):
                return
            runner.refresh()
            runner.once()
            self.closing.wait(CHECK_SECONDS)

    def _tend_runners(self) -> None:
        running = self.supervisor.running()
        for key, (runner, thread) in list(self.runners.items()):
            if not thread.is_alive():
                del self.runners[key]
            elif not runner.stopping and (
                key not in running or running[key].get("stopped") or running[key].get("halted")
            ):
                runner.stop()
        for key, record in running.items():
            if key in self.runners or key in self.dead or not self._factory_runs(record):
                continue
            cfg, config = load_config(self.config), str(self.config)
            runner = Runner(
                key,
                self.state,
                cfg["supervisor"]["max_agents"],
                cfg["agent"],
                branch_only=self._branch_only,
                changed=changes(config),
            )
            thread = threading.Thread(target=self._drive, args=(runner,), daemon=True)
            self.runners[key] = runner, thread
            thread.start()

    def tick(self) -> None:
        while not self.typed.empty():
            print(self.act(self.typed.get()), file=sys.stderr, flush=True)
        self.world(time.time())
        team_look.tend(self.config)
        changed = (self.config.stat().st_mtime_ns, team_stamp(self.config))
        if changed != self.changed:
            self.changed, self.supervisor = changed, load(str(self.config))
        self._answer_operations(time.time())
        self._answer_questions(time.time())
        self.supervisor.reconcile()
        self.looking = environments.tend(str(self.config)) or self.looking
        self._tend_runners()
        self._look_for_plans()
        self._answer_setup(time.time())

    def _loop(self) -> None:
        while not self.closing.wait(CHECK_SECONDS):
            try:
                self.tick()
            except Exception as e:
                print(f"trying again after {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def close(self) -> None:
        """End every runner before the folder goes, so that none of them writes it back."""
        self.closing.set()
        (self.root / "stop").touch()
        if self.loop.is_alive():
            self.loop.join()
        for runner, thread in self.runners.values():
            while thread.is_alive():
                runner.stop()
                thread.join(STOP_AGAIN_SECONDS)
        if self.looking:
            self.looking.wait(JOIN_SECONDS)
        with locked(environments_dir(self.state) / "look.lock"):
            pass


def _listen(typed: queue.Queue[str], ended: Callable[[], None] | None = None) -> None:
    for line in sys.stdin:
        if line.strip():
            typed.put(line)
    if ended:
        ended()


def rough_ticket(state: Path) -> None:
    """A claim whose runs failed, so that a simulated board's Rough Tickets page has one."""
    log_event(state, "start", ROUGH, reason="claimed by the factory")
    for _ in range(FAILED):
        log_event(state, "wake", ROUGH, ok=False, error="the tests never finished (made up)")


def cut_off(root: Path) -> None:
    """Keep a practice board from what is its person's: their HOME, their sign-ins and their code tools."""
    home = root / "home"
    home.mkdir()
    for name in ("gh", "glab", "acli", "claude", "codex"):
        shim = root / "bin" / name
        shim.write_text("#!/bin/sh\necho 'Not on the practice board.' >&2\nexit 1\n")
        shim.chmod(0o755)
    os.environ.update(HOME=str(home), GIT_CONFIG_NOSYSTEM="1", GIT_SSH_COMMAND="false", GIT_TERMINAL_PROMPT="0")


def _interrupt(*_: object) -> None:
    """Stop once: a second signal must not cut the cleanup short."""
    for name in SIGNALS:
        signal.signal(name, signal.SIG_IGN)
    raise KeyboardInterrupt


def stand_in_for_aws(folder: Path) -> None:
    """Put `sim_aws` first on PATH as `aws`, so that a check added on the simulator never reaches a real account."""
    folder.mkdir(parents=True, exist_ok=True)
    shim = folder / "aws"
    shim.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -B {shlex.quote(str(KIT / "factory" / "sim_aws.py"))} "$@"\n'
    )
    shim.chmod(0o755)
    os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ.get('PATH', os.defpath)}"


def simulate(
    root: Path,
    tickets: int,
    pace: float,
    port: int,
    show: bool,
    claim: str,
    max_tickets: int,
    by: str,
    tour: bool = False,
    practice: bool = False,
    minutes: float = 0,
    follow: bool = False,
    planned: bool = True,
) -> None:
    os.environ["CLAUDE_CONFIG_DIR"] = str(root / "claude")
    stand_in_for_aws(root / "bin")
    if practice:
        cut_off(root)
    site = make_site(root / "tracker.json")
    real = real_limits(Path("factory.toml")) if by == "auto" else None
    limits, reports = real or (made_up_limits(root, "requests" if by == "auto" else by), None)
    sim = Simulation(root, tickets, pace, f"http://127.0.0.1:{site.server_port}", claim, max_tickets, limits, reports)
    if not planned:
        shutil.rmtree(plans_dir(root / "control"))
    sim.world(time.time())
    rough_ticket(sim.state)
    sim.supervisor.reconcile()
    server, link = make_board(Sources.from_config(str(sim.config)), str(sim.config), port, REFRESH_SECONDS, practice)
    link += "#tour" if tour else ""
    whose = "your real ones" if real else "made up"
    print(
        f"Simulated board: {link}\nThe models' limits are {whose}.\n{WORLD_HELP}\n"
        "Ctrl+C stops it and deletes the tickets.",
        flush=True,
    )
    if show:
        webbrowser.open(link)
    ended = server.shutdown if follow else None
    threading.Thread(target=_listen, args=(sim.typed, ended), daemon=True).start()
    if minutes:
        late = threading.Timer(minutes * 60, server.shutdown)
        late.daemon = True
        late.start()
    with open(root / "runs.log", "w") as log, redirect_stdout(log), server, site:
        threading.Thread(target=site.serve_forever, daemon=True).start()
        try:
            sim.loop.start()
            server.serve_forever()
        finally:
            sim.close()
            site.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Try the board on made-up tickets.")
    parser.add_argument(
        "--tickets", type=int, help=f"how many tickets to start with: all, or {PRACTICE_TICKETS} to practice"
    )
    parser.add_argument("--pace", type=float, default=8, help="seconds each step of a stand-in agent takes")
    parser.add_argument("--port", type=int, default=PORT + 1, help="0 picks a free one")
    parser.add_argument(
        "--max-tickets", type=int, default=MAX_TICKETS, help="how many tickets the factory may hold at once"
    )
    parser.add_argument(
        "--limits",
        choices=("auto", "requests", "tokens", SUBSCRIPTION),
        default="auto",
        help="auto shows your real limits if it can tell what they are; the others are made up",
    )
    parser.add_argument(
        "--claim",
        choices=("pick", "auto"),
        default="pick",
        help="whether you pick ready tickets on the page, or the factory claims them by itself",
    )
    parser.add_argument("--tour", action="store_true", help="start with the tour for new people")
    parser.add_argument("--minutes", type=float, default=0, help="stop by itself after this long")
    parser.add_argument("--practice", action="store_true", help="mark every page as practice and reach nothing real")
    parser.add_argument("--follow", action="store_true", help="stop when the input ends, as the board's own does")
    parser.add_argument("--no-plans", action="store_true", help="start without plans, which shows the example ones")
    add_open_option(parser)
    args = parser.parse_args(argv)
    ci.RETRY_MIN = CHECK_SECONDS
    for name in SIGNALS:
        signal.signal(name, _interrupt)
    try:
        with tempfile.TemporaryDirectory(prefix="board-sim-") as folder:
            simulate(
                Path(folder),
                (PRACTICE_TICKETS if args.practice else len(CASES)) if args.tickets is None else args.tickets,
                args.pace,
                args.port,
                args.open,
                args.claim,
                args.max_tickets,
                args.limits,
                args.tour or args.practice,
                args.practice,
                args.minutes,
                args.follow,
                not args.no_plans,
            )
    except KeyboardInterrupt:
        print("Stopped, and deleted the simulated tickets.")
    except OSError as e:
        print(f"could not serve on port {args.port}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
