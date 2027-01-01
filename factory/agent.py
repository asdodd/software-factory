"""Run one ticket's agent: linger asleep, wake when its inbox has events.

The model is called only on a wake. Waiting is a file check, so a sleeping
agent costs no requests. factory.turns says how many agents are awake at once
and whose turn is next.

Two roles take turns. The work agent takes the ticket to an open MR in one run.
When it leaves `Next: review` in tickets/<KEY>/STATE.md, the runner wakes the
review agent, in its own session and on its own model. Its findings then wake
the work agent again, in the session it built the change in. A second review, in
the first one's session, follows only when the first asked for major changes, or
a person did. When triage, plan and build should run on different models or efforts
(factory/choosing.py), the work takes a run for each, in one session. After that only
news wakes it: comments, a failed CI run, a conflict, an edited ticket.

News is held until it has been quiet for a while and CI has finished, so one
wake handles all of it. What the user or their people write is not held. Nor is
a conflict: resolving it starts CI again, so the run it would wait for tells
nothing. Events leave the inbox only after a wake succeeds; a
failed wake is retried with backoff.
"""

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import nullcontext, suppress
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from factory import (
    acceptance,
    catalog,
    choosing,
    env_keys,
    inbox,
    limits,
    model_access,
    plans,
    project_notes,
    recurring,
    review_posts,
    sign_in,
    turns,
    workspaces,
)
from factory.choosing import Choice, Chooser, Known
from factory.config import DEFAULT_AGENT as DEFAULT_AGENT
from factory.config import load_config, team_stamp
from factory.driver import hold_awake, person_drives
from factory.hook import FACTORY_RUN
from factory.merge_rules import deny
from factory.services import branch_only, branch_only_note, projects, target_lists, targets_note, usual
from factory.store import computer, freed_path, inbox_dir, log_event, read_halt, read_record, read_watch, update_record
from factory.tracker import Scope, ServiceError, named_branches
from factory.verdict import Verdict, read_verdict

RATE_LIMIT = re.compile(r"\b429\b|rate.?limit|too many requests|overloaded|usage limit", re.IGNORECASE)
SIGNED_OUT = re.compile(
    r"\A(?:not logged in|invalid api key|oauth (?:token|authentication)\b[^\n]*(?:expired|revoked))|· please run"
    r" /login\s*\Z",
    re.IGNORECASE,
)
SIGNED_OUT_LINE = re.compile(r"^(?:error: )?not logged in\b|\brun `?codex login\b", re.IGNORECASE | re.MULTILINE)
SIGNED_OUT_EVENT = re.compile(r"\bnot logged in\b|\b401 unauthorized\b|\bcodex login\b", re.IGNORECASE)
NOBODY = ("", "nothing", "none", "-")
FINISHED = ("", "none", "nothing", "done", "-")
URGENT = ("start", "continue", "criteria", "fields", "review", "review_changes", "user", "conflict", "cleanup")
MR_REVIEW = "MR review"
NO_VERDICT = "The review left no verdict in REVIEW.md"
RESOLVED = "Resolving a merge conflict changed what the code does. Review what that changed, not the whole MR again."
WATCH_SECONDS = 1
CI_PENDING = ("running", "unknown")
SHOWN = ("kind", "author", "from_person", "reviewer", "mr", "where", "thread", "text")
RETRY_SECONDS = 60
RETRY_MAX_SECONDS = 3600
RATE_LIMIT_SECONDS = 1800
KILL_SECONDS = 10
CHANGES_SHOWN = 50
NAP_SECONDS = 0.5


def parse_state(text: str) -> dict[str, str]:
    """The `Field: value` lines of STATE.md, before its log."""
    fields = {}
    for line in text.split("\n## ", 1)[0].splitlines():
        name, sep, value = line.partition(":")
        if sep and name and not name.startswith(("#", "-", " ")):
            fields[name.strip().lower()] = value.strip().strip("`").strip()
    return fields


@dataclass
class Outcome:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False

    @property
    def result(self) -> dict:
        try:
            parsed = json.loads(self.stdout)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.result.get("is_error")

    @property
    def rate_limited(self) -> bool:
        return not self.ok and bool(RATE_LIMIT.search(self.stdout + self.stderr))

    @property
    def signed_out(self) -> bool:
        if self.ok or self.timed_out:
            return False
        said = str(self.result.get("result") or "")
        if SIGNED_OUT.search(said) or SIGNED_OUT_LINE.search(self.stderr):
            return True
        return any(SIGNED_OUT_EVENT.search(message) for message in failure_messages(self.stdout))

    @property
    def error(self) -> str:
        if self.timed_out:
            return "timed out"
        if self.signed_out:
            return "the agent's program is signed out"
        return "rate limited" if self.rate_limited else f"exit code {self.returncode}"


def failure_messages(printed: str) -> Iterator[str]:
    """What `codex exec --json` says went wrong: its "error" and "turn.failed" events, never the agent's own text."""
    for line in printed.splitlines():
        try:
            event = json.loads(line)
            if event["type"] == "error":
                yield str(event["message"])
            elif event["type"] == "turn.failed":
                yield str(event["error"]["message"])
        except (ValueError, TypeError, KeyError, RecursionError):
            continue


def thread_id(printed: str) -> str | None:
    """The session ID Codex chose, from the output of `codex exec --json`: one event on each line, one of them
    {"type": "thread.started", "thread_id": ...} (codex-rs/exec/src/exec_events.rs in github.com/openai/codex)."""
    for line in printed.splitlines():
        try:
            event = json.loads(line)
            if event["type"] == "thread.started" and isinstance(event["thread_id"], str):
                return event["thread_id"]
        except (ValueError, TypeError, KeyError, RecursionError):
            continue
    return None


def _watch(printed: Path, done: threading.Event, found: Callable[[str], object]) -> None:
    """Pass on the thread ID as soon as a run prints it, so the board can follow a first run."""
    while True:
        over = done.wait(WATCH_SECONDS)
        session = thread_id(printed.read_text(errors="replace"))
        if session:
            found(session)
        if session or over:
            return


def _clock(at: float) -> str:
    return datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds")


def role_for(events: list[dict]) -> str:
    return "review" if any(e["kind"] == "review" for e in events) else "work"


def fill(agent: dict, name: str, key: str, prompt: str, session: str, model: str) -> list[str]:
    """The agent's command from the settings, with its placeholders filled in."""
    parts = deny(agent[name]) + (agent["model_args"] if model else [])
    return [
        p.replace("{key}", key).replace("{session}", session).replace("{model}", model).replace("{prompt}", prompt)
        for p in parts
    ]


def command_for(agent: dict, name: str, key: str, prompt: str, session: str, chosen: Choice) -> list[str]:
    """The agent's command on the chosen model, and at the chosen effort."""
    effort = choosing.effort_args(agent) if chosen.effort else []
    return [
        *fill(agent, name, key, prompt, session, chosen.model),
        *(part.replace("{effort}", chosen.effort) for part in effort),
    ]


def known(config: str) -> Known:
    """The limits and efforts that were reported last. Settings or files that can't be read say nothing."""
    try:
        cfg = load_config(config)
        state, control = cfg["supervisor"]["state_dir"], cfg["supervisor"]["control_dir"]
        found, at = limits.now(state, control, cfg.get("limits", {}), time.time())
        return Known(found, at, catalog.efforts(catalog.read(state)))
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
        print(f"what is left of the models' limits can't be read: {e}", file=sys.stderr, flush=True)
        return Known()


def per_clone(rules: str, clones: Sequence[Path]) -> str:
    """The rules, with each that names {clone} written once for every clone and left out when there is none."""
    return ",".join(
        rule.replace("{clone}", shlex.quote(str(clone)))
        for rule in rules.split(",")
        for clone in (clones if "{clone}" in rule else [""])
    )


def for_role(agent: dict, name: str, role: str, ticket: Path, clones: Sequence[Path] = ()) -> dict:
    """The settings with the named command as this role runs it. A review gets review_only in place of what its
    flags held, and review_never added. A command without the flag is left as it is."""
    if role != "review":
        return agent
    parts = list(agent[name])
    for setting, adds in (("review_only", False), ("review_never", True)):
        for flag, rules in agent[setting].items():
            if flag in parts[:-1]:
                at = parts.index(flag) + 1
                rules = per_clone(rules, clones).replace("{ticket}", ticket.absolute().as_posix())
                parts[at] = f"{parts[at]},{rules}" if adds else rules
    return {**agent, name: parts}


def told_guard(command: list[str]) -> dict[str, str]:
    """The run's permission rules, for the guard: it leaves a command alone when changing it could get around one."""
    flags = {"--allowedTools": "FACTORY_ALLOWED_TOOLS", "--disallowedTools": "FACTORY_DENIED_TOOLS"}
    return {name: command[command.index(flag) + 1] for flag, name in flags.items() if flag in command[:-1]}


def signal_group(proc: subprocess.Popen | None, sig: int) -> None:
    """Signal a run. One that has just exited can't be: macOS answers that with a PermissionError."""
    if proc and proc.poll() is None:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, sig)


def finish(proc: subprocess.Popen, timeout: float) -> Outcome:
    """Wait for a run, and end one that takes too long."""
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        signal_group(proc, signal.SIGTERM)
        try:
            out, err = proc.communicate(timeout=KILL_SECONDS)
        except subprocess.TimeoutExpired:
            signal_group(proc, signal.SIGKILL)
            out, err = proc.communicate()
    return Outcome(proc.returncode, out, err, timed_out)


def _read(command: list[str], outcome: Outcome) -> Outcome:
    """A run of a harness plug-in, in the shape that Claude Code prints one."""
    program = choosing.program(command)
    access = model_access.accesses().get(program[-1].rsplit("/", 1)[-1]) if program else None
    if not access or not access.read or outcome.timed_out:
        return outcome
    try:
        said = json.dumps(access.read(outcome.returncode, outcome.stdout, outcome.stderr))
    except Exception as e:
        why = f"the plug-in couldn't read the run: {type(e).__name__}: {e}"
        said = json.dumps({"result": why, "is_error": True})
    return Outcome(outcome.returncode, said, outcome.stderr)


def launch(
    command: list[str],
    key: str,
    cwd: Path,
    timeout: float,
    started: Callable[[subprocess.Popen], object] = lambda proc: None,
    env: Mapping[str, str] | None = None,
) -> Outcome:
    """Run an agent's command to its end, as the run of `key`. `started` gets the process, so it can be stopped."""
    try:
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            text=True,
            errors="replace",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env={**(os.environ if env is None else env), FACTORY_RUN: key, **told_guard(command)},
        )
    except OSError as e:
        return Outcome(127, stderr=f"{e}\n")
    try:
        started(proc)
        return _read(command, finish(proc, timeout))
    finally:
        signal_group(proc, signal.SIGKILL)


class Runner:

    def __init__(
        self,
        key: str,
        state_dir: str | Path,
        max_agents: int,
        agent: dict,
        max_failures: int = 5,
        max_per_model: int = 0,
        projects: Callable[[], dict[str, str]] = dict,
        workspace: Path | None = None,
        branch_only: Callable[[], list[str]] = list,
        changed: Callable[[], dict | None] = lambda: None,
        targets: Callable[[], Mapping[str, str | list[str]]] = dict,
        halted: Callable[[], list[str]] = list,
        scope: Callable[[], list[str]] = list,
        known: Callable[[], Known] = Known,
        about_project: Callable[[], str] = str,
    ):
        self.key = key
        self.state = Path(state_dir)
        self.max_agents = max_agents
        self.max_per_model = max_per_model
        self.max_failures = max_failures
        self.projects = projects
        self.workspace = workspace
        self.branch_only = branch_only
        self.changed = changed
        self.targets = targets
        self.halted = halted
        self.scope = scope
        self.known = known
        self.about_project = about_project
        self.agent = {**DEFAULT_AGENT, **agent}
        self.last_beat = 0.0
        self.stopping = False
        self.idle = False
        self.proc: subprocess.Popen | None = None

    def _signal(self, sig: int) -> None:
        signal_group(self.proc, sig)

    def _run(
        self,
        template: str,
        prompt: str,
        session: str,
        chosen: Choice,
        timeout: float,
        found: Callable[[str], object] | None = None,
        role: str = "work",
    ) -> Outcome:
        done = threading.Event()

        def beat():
            while not done.wait(self.agent["heartbeat_seconds"]):
                self._touch()

        printed = tempfile.NamedTemporaryFile("r", errors="replace")
        threads = [threading.Thread(target=beat, daemon=True)]
        if found:
            threads.append(threading.Thread(target=_watch, args=(Path(printed.name), done, found), daemon=True))
        for thread in threads:
            thread.start()
        clones = workspaces.clones(Path(self.workspace), self.key) if self.workspace else []
        agent = for_role(self.agent, template, role, Path(self.agent["tickets_dir"]) / self.key, clones)
        command = command_for(agent, template, self.key, prompt, session, chosen)
        started = time.time()
        try:
            with open(printed.name, "w") as out:
                self.proc = subprocess.Popen(
                    command,
                    text=True,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                    env={**os.environ, FACTORY_RUN: self.key, **told_guard(command)},
                )
            with sign_in.proving(self.state, started):
                outcome = finish(self.proc, timeout)
            outcome = _read(command, replace(outcome, stdout=printed.read()))
        except OSError as e:
            outcome = Outcome(127, stderr=f"{e}\n")
        finally:
            self.proc = None
            done.set()
            for thread in threads:
                thread.join()
            printed.close()
        sign_in.seen(self.state, command[0], started, outcome.ok, outcome.signed_out)
        print(f"{self.key}: {'ok' if outcome.ok else outcome.error}\n{outcome.stdout}{outcome.stderr}", flush=True)
        return outcome

    def _touch(self) -> None:
        update_record(self.state, self.key, lambda r: r.update(heartbeat=time.time()))

    def _ticket_file(self, name: str) -> str:
        path = Path(self.agent["tickets_dir"]) / self.key / name
        return path.read_text() if path.exists() else ""

    def _state_text(self) -> str:
        return self._ticket_file("STATE.md")

    def _may_review(self, record: dict, events: list[dict]) -> bool:
        """The first review always runs. Another needs major changes on a ticket that isn't easy, and max_reviews.
        Neither limits one that follows a person's request, one that their takeover cut short, or one after a conflict
        whose solution changed what the code does."""
        done = record.get("reviews", 0)
        if not done or record.get("review_due") or any(e.get("from_person") or e["kind"] == "conflict" for e in events):
            return True
        return bool(record.get("major")) and done < self.agent["max_reviews"] and not self._easy()

    def _difficulty(self) -> str:
        """As STATE.md says now, or nothing before triage."""
        said = parse_state(self._state_text()).get("difficulty", "")
        return said.split("(")[0].strip(" .").lower()

    def _easy(self) -> bool:
        """A ticket whose difficulty can't be read counts as hard."""
        return self._difficulty() == choosing.EASY

    def _plan(self, events: list[dict]) -> tuple[str, str, Choice]:
        """(the step a run would start at, the last one it would do, the model and effort for them)"""
        fields = parse_state(self._state_text())
        chooser = Chooser(self.agent, self._difficulty(), self.known())
        if role_for(events) == "review":
            built = [
                one["model"]
                for one in read_record(self.state, self.key).get("worked", [])
                if one["step"] == choosing.BUILD
            ]
            return choosing.REVIEW, choosing.REVIEW, chooser.choose(choosing.REVIEW, built[-1] if built else "")
        started = bool(read_record(self.state, self.key).get("mrs"))
        step = choosing.BUILD if started else choosing.step_of(fields.get("next", ""))
        return step, chooser.until(step), chooser.choose(step)

    def _about_repos(self) -> str:
        """The factory stops a ticket in a halted repo only once it knows that the ticket is in it."""
        said = ""
        if not read_record(self.state, self.key).get("repos") and (listed := self.scope()):
            said = (
                f"\n{self.key} names no repo. Choose from its text, as triage says, among {', '.join(listed)}, and "
                "list each one you change under Repos: in STATE.md."
            )
        if halted := self.halted():
            said += (
                f"\nA person halted {', '.join(halted)}. Change, push and open nothing there. If {self.key} needs one "
                "of them, list it under Repos: in STATE.md and end the run."
            )
        return said

    def _worked_in(self) -> list[str]:
        """The repos that have a clone of this ticket's own, whether or not STATE.md lists them."""
        folder = Path(self.workspace or ".") / "worktrees" / self.key
        return sorted(p.name for p in folder.glob("*") if (p / ".git").exists()) if self.workspace else []

    def _clones_note(self) -> str:
        return workspaces.review_note(Path(self.workspace or "."), self.key, self.targets(), self._branches())

    def _branches(self) -> list[str]:
        """The branches the ticket names, in its own text or in STATE.md."""
        return read_record(self.state, self.key).get("branches", [])

    def _since_a_person(self) -> str:
        """What a reviewer that goes on in its own session must know: what it read there may be out of date."""
        record = read_record(self.state, self.key)
        if not record.get("person_worked") or not record.get("sessions", {}).get("review"):
            return ""
        cut = " Your last review was stopped before it was done, and doesn't count." if record.get("review_due") else ""
        return (
            f"\nSince your last run a person took {self.key} over and prompted its implementer, so files were edited "
            f"after you read them.{cut} Don't rely on what you read or concluded before: read the ticket, the diff and "
            "every changed file again, and review the whole change as it is now."
        )

    def wake(self, events: list[dict]) -> bool:
        before, reviewed = self._state_text(), self._ticket_file("REVIEW.md")
        role = role_for(events)
        step, last, choice = self._plan(events)
        lines = "\n".join(json.dumps({k: e[k] for k in SHOWN if k in e} | {"sent": _clock(e["at"])}) for e in events)
        template = self.agent["review_prompt" if role == "review" else "prompt"]
        prompt = template.format(key=self.key, events=lines)
        chosen = recurring.delivery(self.state, self.key) if role == "work" else ""
        if chosen:
            prompt += (
                f"\nThe person chose on the board how {self.key} is delivered: {recurring.DELIVERIES[chosen]}. "
                f"If ai/{self.key} already holds the change, check it, run gates and publish it; don't rebuild."
            )
        if self.workspace:
            prompt += f"\nThe folders tickets/ and worktrees/ named here are in {Path(self.workspace).absolute()}."
        if role == "review" and read_record(self.state, self.key).get("no_verdict"):
            prompt += (
                f"\nYour last run left no verdict in {self.agent['tickets_dir']}/{self.key}/REVIEW.md, the only place "
                "the factory reads it. If that review was done, don't repeat it: write its verdict there, with the "
                "block the review skill shows."
            )
        if role == "review":
            prompt += self._since_a_person()
        triaging = role == "work" and step == choosing.TRIAGE
        into = targets_note(self.targets(), role == "review", self.key, self._branches(), triaging)
        if into:
            prompt += f"\n{into}"
        if role == "review" and self.workspace and (clones_said := self._clones_note()):
            prompt += f"\n{clones_said}"
        prompt += self._about_repos()
        if project := self.about_project():
            prompt += f"\n{project}"
        note = branch_only_note(self.key, self.branch_only(), read_record(self.state, self.key).get("repos", []))
        if note:
            asked = " The board choice above is that ask." if chosen in ("mr", "draft") else ""
            prompt += (
                f"\n{note} For an MR in a branch-only repo that a person asked for, pass --asked to factory.tool"
                f" open-mr.{asked}"
            )
        if role == "work":
            prompt += choosing.goes_on(self.key, step, read_record(self.state, self.key).get("worked", []))
        prompt += choosing.only(self.key, step, last)
        started = time.time()
        watched = self.workspace if role == "review" else None
        clones = workspaces.snapshot(watched, self.key) if watched else {}
        outcome, session = self._converse(prompt, role, choice)
        if self.stopping:
            self._run(
                "resume",
                self.agent["checkpoint"].format(key=self.key),
                session,
                choice,
                self.agent["checkpoint_seconds"],
                role=role,
            )
        if watched:
            self._report_changes(workspaces.changes(clones, workspaces.snapshot(watched, self.key)))
        cut = role == "review" and self.stopping
        verdict = read_verdict(self._ticket_file("REVIEW.md"), reviewed) if role == "review" and not cut else None
        self._settle(outcome, before, events, session, role, verdict, (step, last))
        if not cut and (role == "review" or self._state_text() != before):
            self._note_models(outcome, step, choice)
        log_event(
            self.state,
            "wake",
            self.key,
            role=role,
            model=choice.model,
            effort=choice.effort,
            step=step,
            why=choice.why,
            ok=outcome.ok and not cut,
            major=bool(verdict and verdict.major),
            error="stopped" if cut else None if outcome.ok else outcome.error,
            seconds=round(time.time() - started, 1),
            requests=outcome.result.get("num_turns"),
            cost_usd=outcome.result.get("total_cost_usd"),
        )
        return outcome.ok and not cut

    def _note_models(self, outcome: Outcome, step: str, chosen: Choice) -> None:
        """Keep which model did which step, once a run did any of it."""
        if not outcome.ok:
            return
        steps = choosing.worked(step, parse_state(self._state_text()).get("next", ""))
        used = outcome.result.get("modelUsage")
        fresh = choosing.note(steps, chosen, used if isinstance(used, dict) else {})
        if fresh:
            update_record(self.state, self.key, lambda r: r.update(worked=choosing.add(r.get("worked", []), fresh)))

    def _report_changes(self, found: list[str]) -> None:
        """Tell the work agent what a review changed."""
        if not found:
            return
        log_event(self.state, "review_changes", self.key, changes=found)
        shown = [f"- {line}" for line in found[:CHANGES_SHOWN]]
        if len(found) > len(shown):
            shown.append(f"- and {len(found) - len(shown)} more, in the factory's event log")
        inbox.enqueue(
            self.state,
            self.key,
            "review_changes",
            "A review may change nothing, but these changed while it ran. The factory deleted and reverted "
            "nothing: put them right. A worktree outside this ticket's folder may be another session's, so check "
            "whose it is before removing it.\n"
            + "\n".join(shown),
        )

    def _converse(self, prompt: str, role: str, chosen: Choice) -> tuple[Outcome, str]:
        """Resume the role's saved session, or start one when there is none or it is lost."""
        timeout = self.agent["wake_timeout_minutes"] * 60
        saved = read_record(self.state, self.key).get("sessions", {}).get(role)
        if saved:
            session = saved
            outcome = self._run("resume", prompt, session, chosen, timeout, role=role)
            lost = outcome.returncode != 0 and not (outcome.rate_limited or outcome.timed_out or outcome.signed_out)
            if not lost or self.stopping:
                return outcome, session
        session = str(uuid.uuid4())
        update_record(self.state, self.key, lambda r: r.setdefault("sessions", {}).update({role: session}))
        if role == "work":
            prompt = f"{self.agent['rebuild'].format(key=self.key)}\n\n{prompt}"

        def keep(found: str) -> None:
            update_record(self.state, self.key, lambda r: r.setdefault("sessions", {}).update({role: found}))

        outcome = self._run("first", prompt, session, chosen, timeout, keep, role)
        return outcome, outcome.result.get(self.agent["session_field"]) or thread_id(outcome.stdout) or session

    def _settle(
        self,
        outcome: Outcome,
        before: str,
        events: list[dict],
        session: str,
        role: str,
        verdict: Verdict | None,
        steps: tuple[str, str] = (choosing.BUILD, choosing.BUILD),
    ) -> None:
        """Record what the wake led to, and queue what follows if nobody has to act first."""
        after = self._state_text()
        fields = parse_state(after)
        waiting = fields.get("waiting on", "")
        following = fields.get("next", "").lower()
        if verdict and waiting.lower() in (*NOBODY, MR_REVIEW.lower()):
            waiting, following = "" if verdict.findings else MR_REVIEW, "respond"
        done = role == "work" and (following == "review" or waiting.lower() == MR_REVIEW.lower())
        wrapping = any(e["kind"] == "cleanup" for e in events)
        unmet = acceptance.unmet(self._ticket_file("handoff.json")) if done and not wrapping else []
        due = done and not wrapping and bool(read_record(self.state, self.key).get("review_due"))
        if unmet:
            waiting, following = "", "criteria"
        elif due:
            waiting, following = "", "review"
        going = bool(after) and waiting.lower() in NOBODY and following not in FINISHED
        stalled = going and after == before and not verdict and not due
        order, (start, last) = choosing.STEPS.index, steps
        handed = last != choosing.BUILD and role == "work" and order(choosing.step_of(following)) > order(start)
        complete = {"stage", "next", "waiting on"} <= fields.keys()
        lost = bool(after) and not stalled and not verdict and not complete and waiting.lower() in NOBODY
        ask = lost and not read_record(self.state, self.key).get("told_fields")
        named = [part.split()[0].strip("`") for part in fields.get("repos", "").split(",") if part.strip()]
        named = [name for name in named if name.lower() not in NOBODY]
        known = self.projects()
        named += [name for name in self._worked_in() if name in known and name not in named]
        branches = list(named_branches(f"Branches: {fields.get('branches', '')}"))
        now = time.time()

        def change(r: dict) -> None:
            r.setdefault("sessions", {})[role] = session
            r.update(last_wake=now, last_exit=outcome.returncode, heartbeat=now)
            r.pop("retry_at", None)
            if role == "work":
                r["ci"] = "unknown"
            r["repos"] = list(dict.fromkeys([*r.get("repos", []), *(name for name in named if name in known)]))
            r["untracked"] = [name for name in named if name not in r["repos"]] if known else []
            if branches and branches[0].lower() not in NOBODY:
                r["branches"] = branches
            if self.stopping:
                return
            r.pop("waiting", None)
            if any(e.get("from_person") for e in events):
                r["auto_wakes"] = 0
            if outcome.signed_out:
                r.update(last_error=outcome.error, retry_at=now + sign_in.RETRY_SECONDS)
                return
            if not outcome.ok or stalled:
                r["failures"] = r.get("failures", 0) + 1
                still = NO_VERDICT if role == "review" else "STATE.md did not change"
                r["last_error"] = outcome.error if not outcome.ok else still
                delay = min(RETRY_MAX_SECONDS, RETRY_SECONDS * 2 ** (r["failures"] - 1))
                r["retry_at"] = now + (RATE_LIMIT_SECONDS if outcome.rate_limited else delay)
                if stalled and outcome.ok and role == "review":
                    r["no_verdict"] = True
                return
            for name in ("failures", "last_error", "no_verdict"):
                r.pop(name, None)
            if any(e["kind"] == "cleanup" for e in events):
                r["wrapped"] = True
            if role == "review":
                r.update(reviews=r.get("reviews", 0) + 1, major=bool(verdict and verdict.major))
                r.pop("review_due", None)
                r.pop("person_worked", None)
                if verdict:
                    r.pop("unposted", None)
                    r.pop("uncovered", None)
                    r["review"] = review_posts.queued(verdict.block, verdict.major, verdict.findings)
                if any(e.get("text") != RESOLVED for e in events):
                    r.pop("unreviewed", None)
            if role == "work" and done and not unmet and r.get("major") and self._easy():
                conflict = any(e["kind"] == "conflict" for e in events)
                if not r.get("unreviewed") and (following != "review" or conflict or not self._may_review(r, events)):
                    r["unreviewed"] = True
                    r.pop("said_ready", None)
                    if r.get("asked") == "ready":
                        r.pop("asked")
            r.pop("told_fields", None)
            if lost:
                r["told_fields"] = True
            if not after:
                r["waiting"] = f"a look at the run: the agent wrote no {self.agent['tickets_dir']}/{self.key}/STATE.md"
            elif ask:
                pass
            elif lost and not going:
                r["waiting"] = (
                    f"a look at {self.agent['tickets_dir']}/{self.key}/STATE.md: it still lacks a Stage, Next or"
                    " Waiting on line after the agent was told to fix it"
                )
            elif waiting.lower() not in NOBODY:
                r["waiting"] = waiting
            elif following == "review" and not self._may_review(r, events):
                r["waiting"] = MR_REVIEW
            elif going and not handed:
                r["auto_wakes"] = r.get("auto_wakes", 0) + 1
                if r["auto_wakes"] > self.agent["max_auto_wakes"]:
                    r["waiting"] = f"a go-ahead to continue: {self.agent['max_auto_wakes']} runs without a person" + (
                        f", and {len(unmet)} acceptance criteria still fail" if unmet else ""
                    )

        record = update_record(self.state, self.key, change)
        if person_drives(record):
            return
        if record and ask and outcome.ok and not self.stopping and "waiting" not in record:
            inbox.enqueue(
                self.state,
                self.key,
                "fields",
                f"{self.agent['tickets_dir']}/{self.key}/STATE.md lacks the fields the factory reads, so it can't tell "
                "what is next. Keep what it says, and add before its first `## ` heading one line each: "
                "`Stage: <stage> (<pass | fail | waiting>)`, `Next: <stage>` and `Waiting on: <nothing, or what>`.",
            )
        elif record and going and outcome.ok and not self.stopping and "waiting" not in record:
            if unmet:
                listed = "\n".join(f"- {one}" for one in unmet)
                inbox.enqueue(
                    self.state,
                    self.key,
                    "criteria",
                    f"The ticket isn't done: these acceptance criteria don't pass yet.\n{listed}\nMeet each one, run "
                    "factory.acceptance again, and update the MR's table. If one needs something only a person can "
                    "give, say what in Waiting on.",
                )
            elif following == "review":
                inbox.enqueue(
                    self.state,
                    self.key,
                    "review",
                    RESOLVED if any(e["kind"] == "conflict" for e in events) else "The MR is open; review it.",
                )
            elif role == "review":
                inbox.enqueue(
                    self.state,
                    self.key,
                    "findings",
                    "The review left findings. The factory posts them on the MR, and they are in "
                    f"{self.agent['tickets_dir']}/{self.key}/REVIEW.md. Handle them.",
                )
            else:
                ended = "The last step is done" if handed else "The last run ended early"
                inbox.enqueue(self.state, self.key, "continue", f"{ended}. Next: {fields['next']}")

    def _beat(self) -> None:
        now = time.time()
        if now - self.last_beat >= self.agent["heartbeat_seconds"]:
            self._touch()
            self.last_beat = now

    def _resting(self, pending: list[dict], chosen: list[dict]) -> bool:
        record = read_record(self.state, self.key)
        if record.get("failures", 0) >= self.max_failures:
            return not any(e["from_person"] and e["received"] > record["last_wake"] for e in pending)
        if time.time() < record.get("retry_at", 0):
            return True
        return self._unposted(record, chosen) or self._holding(record, chosen)

    def _unposted(self, record: dict, events: list[dict]) -> bool:
        """Whether findings wait for their comments, so that the agent has threads to answer in."""
        if "review" not in record or not any(e["kind"] == "findings" for e in events):
            return False
        if any(e["kind"] in URGENT or e.get("from_person") for e in events):
            return False
        return time.time() < min(e["received"] for e in events) + self.agent["max_hold_minutes"] * 60

    def _holding(self, record: dict, events: list[dict]) -> bool:
        """Whether to let more news gather before spending a wake on it."""
        if any(e["kind"] in URGENT or e.get("from_person") for e in events):
            return False
        now = time.time()
        if now >= min(e["received"] for e in events) + self.agent["max_hold_minutes"] * 60:
            return False
        others = [e["received"] for e in events if e["kind"] != "findings"]
        quiet = not others or now >= max(others) + self.agent["quiet_minutes"] * 60
        return not quiet or record.get("ci") in CI_PENDING

    def once(self) -> bool:
        pending = self._without_late_reviews(inbox.pending(self.state, self.key))
        waiting = [p for p in pending if p[1]["kind"] == "review"] or pending
        role, turn = role_for([event for _, event in waiting]), None
        ready = bool(waiting) and not self._resting([e for _, e in pending], [e for _, e in waiting])
        with sign_in.attempt(self.state) if ready else nullcontext(False) as may:
            if may:
                model = self._plan([event for _, event in waiting])[2].model
                turn = turns.take(self.state, self.key, model, self.max_agents, self.max_per_model)
            else:
                turns.leave(self.state, self.key)
            return self._take_turn(turn, role, waiting)

    def _take_turn(self, turn: turns.Turn | None, role: str, waiting: list[tuple[Path, dict]]) -> bool:
        self._beat()
        if turn is None:
            return False
        with turn, hold_awake(self.state, self.key, role):
            if person_drives(read_record(self.state, self.key)):
                return False
            if self._has_clones() and self.wake([event for _, event in waiting]):
                inbox.ack([path for path, _ in waiting])
        return True

    def _without_late_reviews(self, pending: list[tuple[Path, dict]]) -> list[tuple[Path, dict]]:
        """A person who merged every MR has decided, so a review that was still to come is dropped. Not while a branch
        has no MR, or while the MRs haven't been looked at since the last work run."""
        late = [path for path, event in pending if event["kind"] == "review"]
        if not late:
            return pending
        record = read_record(self.state, self.key)
        merged = record.get("mrs") == "merged" and record.get("ci") != "unknown"
        if not merged or read_watch(self.state, self.key).get("branches"):
            return pending

        def change(r: dict) -> None:
            r["waiting"] = MR_REVIEW
            for name in ("failures", "last_error", "no_verdict", "retry_at"):
                r.pop(name, None)

        update_record(self.state, self.key, change)
        inbox.ack(late)
        return [one for one in pending if one[0] not in late]

    def _has_clones(self) -> bool:
        """Give the ticket its own clone of each of its repos. A failure counts as a failed run."""
        if not self.workspace:
            return True
        try:
            workspaces.make(
                self.workspace,
                self.key,
                read_record(self.state, self.key).get("repos", []),
                usual(self.targets(), self._branches()),
            )
        except ServiceError as e:
            self._failed(str(e))
            return False
        here, root = computer(), str(Path(self.workspace).absolute())
        update_record(self.state, self.key, lambda r: r.setdefault("clones", {}).update({here: root}))
        return True

    def _failed(self, why: str) -> None:
        def change(r: dict) -> None:
            r.update(failures=r.get("failures", 0) + 1, last_error=why, retry_at=time.time() + RETRY_SECONDS)

        update_record(self.state, self.key, change)
        print(f"{self.key}: {why}", file=sys.stderr, flush=True)
        log_event(self.state, "error", self.key, reason=why)

    def stop(self, *_: object) -> None:
        """SIGTERM: end the run early and let wake() write a checkpoint."""
        self.stopping = True
        self._signal(signal.SIGTERM)
        if self.idle:
            raise SystemExit(0)

    def _marks(self) -> list[int]:
        """When the inbox last changed, and when a turn last ended."""
        marks = []
        for path in (inbox_dir(self.state, self.key), freed_path(self.state)):
            try:
                marks.append(path.stat().st_mtime_ns)
            except FileNotFoundError:
                marks.append(0)
        return marks

    def _sleep(self, marks: list[int]) -> None:
        """Until sleep_seconds pass, or sooner when there is news or a free turn."""
        until = time.monotonic() + self.agent["sleep_seconds"]
        while not self.stopping and time.monotonic() < until and self._marks() == marks:
            time.sleep(min(NAP_SECONDS, self.agent["sleep_seconds"]))

    def refresh(self) -> None:
        """Take over settings that changed since the last look."""
        cfg = self.changed()
        if cfg:
            sup = cfg["supervisor"]
            self.max_agents, self.max_per_model = sup["max_agents"], sup["max_per_model"]
            self.max_failures, self.agent = sup["max_failures"], {**DEFAULT_AGENT, **cfg.get("agent", {})}

    def forever(self) -> None:
        while not self.stopping:
            record = read_record(self.state, self.key)
            if not record or record.get("stopped") or record.get("halted") or person_drives(record):
                return
            self.refresh()
            marks = self._marks()
            if not self.once():
                self.idle = True
                if not self.stopping:
                    self._sleep(marks)
                self.idle = False


def _addresses(config: str) -> dict[str, str]:
    """Each repo's path, from the settings as they are now. None while they can't be read, so a run isn't lost."""
    try:
        return projects(load_config(config))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(f"{config} can't be read: {e}", file=sys.stderr, flush=True)
        return {}


def changes(config: str) -> Callable[[], dict | None]:
    """Gives the settings each time the file has changed, and None otherwise or while it can't be read."""
    seen = (os.stat(config).st_mtime_ns, team_stamp(config))

    def changed() -> dict | None:
        nonlocal seen
        try:
            at = (os.stat(config).st_mtime_ns, team_stamp(config))
            if at == seen:
                return None
            seen = at
            return load_config(config)
        except (OSError, ValueError, TypeError, AttributeError) as e:
            print(f"{config} can't be read: {e}", file=sys.stderr, flush=True)
            return None

    return changed


def _branch_only(config: str) -> list[str]:
    try:
        return branch_only(load_config(config))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(f"{config} can't be read: {e}", file=sys.stderr, flush=True)
        return []


def _in_scope(config: str) -> list[str]:
    try:
        return sorted(Scope.from_config(load_config(config).get("scope")).repos)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(f"{config} can't be read: {e}", file=sys.stderr, flush=True)
        return []


def _about_project(config: str) -> str:
    try:
        return project_notes.about(load_config(config))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(f"{config} can't be read: {e}", file=sys.stderr, flush=True)
        return ""


def _targets(config: str) -> dict[str, list[str]]:
    """Settings that can't be read end the run: an agent that isn't told would open its MR against the default."""
    try:
        return target_lists(load_config(config))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        raise ServiceError(f"{config} can't be read", str(e)) from e


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one ticket's agent.")
    parser.add_argument("--config", default="factory.toml")
    parser.add_argument("key")
    args = parser.parse_args(argv)
    env_keys.leave_out(os.environ, load_config(args.config))
    if args.key.startswith(recurring.PREFIX):
        from factory import recurring_run

        return recurring_run.run(args.config, args.key)
    if args.key.startswith("SETUP-"):
        from factory import setup_chat

        return setup_chat.run(args.config, args.key)
    if args.key.startswith(plans.PREFIX):
        from factory import plan_run

        return plan_run.run(args.config, args.key)
    cfg = load_config(args.config)
    sup = cfg["supervisor"]
    runner = Runner(
        args.key,
        sup["state_dir"],
        sup["max_agents"],
        cfg.get("agent", {}),
        sup["max_failures"],
        sup["max_per_model"],
        lambda: _addresses(args.config),
        Path(cfg.get("agent", {}).get("tickets_dir", DEFAULT_AGENT["tickets_dir"])).resolve().parent,
        lambda: _branch_only(args.config),
        changes(args.config),
        lambda: _targets(args.config),
        lambda: read_halt(sup["control_dir"]).repos,
        lambda: _in_scope(args.config),
        lambda: known(args.config),
        lambda: _about_project(args.config),
    )
    signal.signal(signal.SIGTERM, runner.stop)
    runner.forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
