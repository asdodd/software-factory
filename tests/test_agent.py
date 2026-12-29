import json
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from fnmatch import fnmatch
from pathlib import Path
from unittest import mock

from factory import inbox, recurring, sign_in, turns
from factory.agent import Outcome, Runner, command_for, launch
from factory.choosing import Choice
from factory.store import read_events, read_record, record_path, update_record, write_record, write_watch

FAKE = (
    "import json, sys, pathlib;"
    "args = sys.argv[1:];"
    "log = pathlib.Path(args[0]);"
    "log.open('a').write(json.dumps(args[1:]) + '\\n');"
    "fail = '--resume' in args and 'gone' in args;"
    "print(json.dumps({'session_id': 'S-new'}));"
    "sys.exit(1 if fail else 0)"
)

SIGNED_OUT = "Not logged in · Please run /login"
ACCOUNT = """import json, pathlib, sys, time
folder = pathlib.Path(sys.argv[1])
(folder / 'tries').open('a').write(sys.argv[2] + chr(10))
said = (folder / 'says').read_text() if (folder / 'says').exists() else ''
time.sleep(float((folder / 'takes').read_text()) if (folder / 'takes').exists() else 0)
print(json.dumps({'session_id': 'S', 'is_error': bool(said), 'result': said or 'done'}))
sys.exit(1 if said else 0)
"""


class SignedOutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state = self.dir / "state"
        command = [sys.executable, "-c", ACCOUNT, str(self.dir)]
        self.agent = {"first": [*command, "first"], "resume": [*command, "resume"]}
        self.runners = {}
        for key in ("A-1", "A-2"):
            write_record(self.state, key, {"key": key, "started": 0, "heartbeat": 0, "sessions": {"work": "old"}})
            inbox.enqueue(self.state, key, "start", "go")
            self.runners[key] = Runner(key, self.state, max_agents=2, agent=self.agent, max_failures=1)

    def tearDown(self):
        self.tmp.cleanup()

    def says(self, text):
        (self.dir / "says").write_text(text)

    def tries(self):
        path = self.dir / "tries"
        return path.read_text().split() if path.exists() else []

    def due(self):
        """As if the wait before the next try were over."""
        mark = sign_in.read(self.state)
        (self.state / "signed-out.json").write_text(json.dumps({**mark, "retry_at": 0}))
        for key in self.runners:
            update_record(self.state, key, lambda r: r.pop("retry_at", None))

    def test_no_failed_run_is_counted_and_the_session_is_kept(self):
        self.says(SIGNED_OUT)
        self.runners["A-1"].once()
        record = read_record(self.state, "A-1")
        self.assertEqual(self.tries(), ["resume"])
        self.assertNotIn("failures", record)
        self.assertEqual(record["sessions"], {"work": "old"})
        self.assertEqual(record["last_error"], "the agent's program is signed out")
        self.assertGreater(record["retry_at"], time.time())
        self.assertEqual(len(inbox.pending(self.state, "A-1")), 1)

    def test_one_run_at_a_time_tries_until_one_works_and_then_all_go_on(self):
        self.says(SIGNED_OUT)
        self.runners["A-1"].once()
        self.assertFalse(self.runners["A-2"].once())
        self.due()
        with sign_in.attempt(self.state) as mine:
            self.assertTrue(mine)
            self.assertFalse(self.runners["A-2"].once())
        self.assertTrue(self.runners["A-2"].once())
        self.assertFalse(self.runners["A-1"].once())
        self.assertEqual(len(self.tries()), 2)
        self.due()
        self.says("")
        self.assertTrue(self.runners["A-1"].once())
        self.assertEqual(sign_in.read(self.state), {})
        self.assertTrue(self.runners["A-2"].once())

    def test_a_try_that_fails_for_another_reason_leaves_it_signed_out(self):
        self.says(SIGNED_OUT)
        self.runners["A-1"].once()
        self.due()
        self.says("API Error: 500 Internal server error")
        self.runners["A-2"].once()
        self.assertEqual(read_record(self.state, "A-2")["failures"], 1)
        self.assertGreater(sign_in.read(self.state)["retry_at"], time.time())

    def test_other_failures_do_not_say_signed_out(self):
        self.says("The login page test failed: the user is not logged in")
        self.runners["A-1"].once()
        self.assertEqual(read_record(self.state, "A-1")["failures"], 1)
        self.assertEqual(sign_in.read(self.state), {})

    def test_a_try_that_keeps_running_frees_the_others(self):
        self.says(SIGNED_OUT)
        self.runners["A-1"].once()
        self.due()
        self.says("")
        (self.dir / "takes").write_text("1")
        marks = []
        look = threading.Timer(0.7, lambda: marks.append(sign_in.read(self.state)))
        with mock.patch.object(sign_in, "PROVEN_SECONDS", 0.2):
            look.start()
            self.runners["A-2"].once()
        look.join()
        self.assertEqual(marks, [{}])

    def test_what_each_program_says_when_signed_out(self):
        for said in (
            SIGNED_OUT,
            "Invalid API key · Fix external API key",
            "OAuth token has expired · Please run /login",
        ):
            with self.subTest(said):
                self.assertTrue(Outcome(1, json.dumps({"is_error": True, "result": said})).signed_out)
        self.assertTrue(Outcome(1, stderr="Error: Not logged in. Run `codex login` first.\n").signed_out)
        self.assertFalse(Outcome(0, json.dumps({"result": SIGNED_OUT})).signed_out)
        failed = {"type": "turn.failed", "error": {"message": "unexpected status 401 Unauthorized"}}
        said = {"type": "item.completed", "item": {"text": "The API answers 401 Unauthorized"}}
        self.assertTrue(Outcome(1, f"{json.dumps(said)}\n{json.dumps(failed)}\n").signed_out)
        self.assertFalse(Outcome(1, f"{json.dumps(said)}\n").signed_out)


CODEX = """
import json, sys, time, pathlib
print(json.dumps({"type": "thread.started", "thread_id": "T-codex"}), flush=True)
record = pathlib.Path(sys.argv[1])
for _ in range(200):
    seen = json.loads(record.read_text())["sessions"]["work"]
    if seen == "T-codex":
        break
    time.sleep(0.05)
pathlib.Path(sys.argv[2]).write_text(seen)
print(json.dumps({"type": "turn.completed", "usage": {}}))
"""


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "state"
        self.log = Path(self.tmp.name) / "calls.log"
        write_record(self.state, "A-1", {"key": "A-1", "started": 0, "heartbeat": 0})
        agent = {
            "first": [sys.executable, "-c", FAKE, str(self.log), "first", "{prompt}"],
            "resume": [sys.executable, "-c", FAKE, str(self.log), "--resume", "{session}", "{prompt}"],
        }
        self.runner = Runner("A-1", self.state, max_agents=1, agent=agent)

    def tearDown(self):
        self.tmp.cleanup()

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_a_run_tells_the_guard_its_permission_rules(self):
        show = "import os; print(os.environ.get('FACTORY_ALLOWED_TOOLS'), os.environ.get('FACTORY_DENIED_TOOLS'))"
        rules = ["--allowedTools", "Read,Bash", "--disallowedTools", "Task,Bash(gh pr merge *)"]
        for flags, told in ((rules, "Read,Bash Task,Bash(gh pr merge *)"), ([], "None None")):
            with self.subTest(flags):
                done = launch([sys.executable, "-c", show, *flags], "A-1", Path(self.tmp.name), 30, env={})
                self.assertEqual(done.stdout.strip(), told)

    def test_sleeps_without_events_but_keeps_its_heartbeat(self):
        self.assertFalse(self.runner.once())
        self.assertEqual(self.calls(), [])
        self.assertGreater(read_record(self.state, "A-1")["heartbeat"], 0)

    def test_heartbeat_is_written_at_most_once_per_interval(self):
        self.runner.once()
        first = read_record(self.state, "A-1")["heartbeat"]
        self.runner.once()
        self.assertEqual(read_record(self.state, "A-1")["heartbeat"], first)
        self.runner.last_beat -= self.runner.agent["heartbeat_seconds"]
        self.runner.once()
        self.assertGreater(read_record(self.state, "A-1")["heartbeat"], first)

    def test_first_wake_starts_a_session_then_later_wakes_resume_it(self):
        inbox.enqueue(self.state, "A-1", "start", "Ticket claimed for you; start it.")
        self.assertTrue(self.runner.once())
        self.assertEqual(read_record(self.state, "A-1")["sessions"], {"work": "S-new"})
        self.assertEqual(inbox.pending(self.state, "A-1"), [])
        inbox.enqueue(self.state, "A-1", "user", "also fix the typo", from_person=True)
        self.runner.once()
        first, second = self.calls()
        self.assertEqual(first[0], "first")
        self.assertIn("rebuild from tickets/a-1/state.md", first[1].lower())
        self.assertEqual(second[:2], ["--resume", "S-new"])
        self.assertIn('"from_person": true, "text": "also fix the typo"', second[2])

    def test_a_codex_session_id_is_saved_while_its_first_run_goes_on(self):
        seen = Path(self.tmp.name) / "seen"
        self.runner.agent["first"] = [sys.executable, "-c", CODEX, str(record_path(self.state, "A-1")), str(seen)]
        inbox.enqueue(self.state, "A-1", "start", "Start it.")
        with mock.patch("factory.agent.WATCH_SECONDS", 0.05):
            self.assertTrue(self.runner.once())
        self.assertEqual(seen.read_text(), "T-codex")
        self.assertEqual(read_record(self.state, "A-1")["sessions"], {"work": "T-codex"})

    def test_a_run_the_computer_cut_short_is_done_again_in_the_same_session(self):
        for kind in ("continue", "review"):
            with self.subTest(kind):
                self.setUp()
                inbox.enqueue(self.state, "A-1", kind, "Go on.")
                with mock.patch.object(self.runner, "_converse", side_effect=KeyboardInterrupt):
                    self.assertRaises(KeyboardInterrupt, self.runner.once)
                again = Runner("A-1", self.state, max_agents=1, agent=self.runner.agent)
                self.assertTrue(again.once())
                self.assertIn("Go on.", self.calls()[-1][-1])
                self.assertEqual(inbox.pending(self.state, "A-1"), [])

    def test_stopping_an_agent_that_has_just_exited_is_not_an_error(self):
        with subprocess.Popen(["true"], start_new_session=True) as proc, proc._waitpid_lock:
            time.sleep(0.3)
            self.assertIsNone(proc.poll())
            self.runner.proc = proc
            self.runner._signal(signal.SIGINT)

    def test_failed_resume_falls_back_to_a_rebuilt_session(self):
        record = read_record(self.state, "A-1")
        record["sessions"] = {"work": "gone"}
        write_record(self.state, "A-1", record)
        inbox.enqueue(self.state, "A-1", "user", "reviewer asked a question")
        self.runner.once()
        resume, first = self.calls()
        self.assertEqual(resume[:2], ["--resume", "gone"])
        self.assertEqual(first[0], "first")
        self.assertEqual(read_record(self.state, "A-1")["sessions"], {"work": "S-new"})

    def at(self, now):
        with mock.patch("factory.agent.time.time", return_value=now):
            return self.runner.once()

    def news(self, received, kind="mr_comment"):
        with mock.patch("factory.inbox.time.time", return_value=received):
            inbox.enqueue(self.state, "A-1", kind, "news", where="a.py:3", thread="7", mr="portal MR 1")

    def test_a_reviewer_who_is_still_writing_causes_one_wake(self):
        for minute in (0, 6, 12):
            self.news(minute * 60)
            self.assertFalse(self.at(minute * 60 + 1))
        self.assertFalse(self.at(21 * 60))
        self.assertTrue(self.at(22 * 60))
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.calls()[0][1].count('"where": "a.py:3", "thread": "7"'), 3)

    def test_news_waits_for_ci_but_not_forever(self):
        self.news(0)
        write_record(self.state, "A-1", {"key": "A-1", "ci": "running"})
        self.assertFalse(self.at(239 * 60))
        self.assertTrue(self.at(240 * 60))
        self.news(300 * 60, "findings")
        write_record(self.state, "A-1", {"key": "A-1", "ci": "passed"})
        self.assertTrue(self.at(311 * 60))

    def test_a_persons_prompt_is_not_held(self):
        self.news(0)
        self.news(1, "user")
        self.assertTrue(self.at(2))

    def test_a_comment_from_the_user_is_not_held_but_a_reviewers_is(self):
        update_record(self.state, "A-1", lambda r: r.update(ci="running"))
        self.news(0)
        self.assertFalse(self.at(1))
        with mock.patch("factory.inbox.time.time", return_value=2):
            inbox.enqueue(self.state, "A-1", "mr_comment", "rename it", author="me", from_person=True)
        self.assertTrue(self.at(3))

    def finish(self, status, following="review", waiting="nothing", events=(("continue", "Go on."),)):
        folder = Path(self.tmp.name) / "tickets" / "A-1"
        folder.mkdir(parents=True, exist_ok=True)
        self.runner.agent["tickets_dir"] = str(folder.parent)
        state = f"Stage: x\nNext: {following}\nWaiting on: {waiting}\n"
        (folder / "handoff.json").write_text(
            json.dumps(
                {"acceptance": [{"criterion": "It sorts", "status": status}, {"criterion": "b", "status": "pass"}]}
            )
        )

        def run(*_):
            (folder / "STATE.md").write_text(f"{state}Run: {time.time()}\n")
            return Outcome(0, "{}"), "S"

        with mock.patch.object(self.runner, "_converse", run):
            for event in events:
                inbox.enqueue(self.state, "A-1", *event)
            self.assertTrue(self.runner.once())
        return [event for _, event in inbox.pending(self.state, "A-1")]

    def test_an_agent_that_says_it_is_done_goes_back_while_a_criterion_fails(self):
        for following, waiting in (("review", "nothing"), ("respond", "MR review")):
            with self.subTest(following):
                [event] = self.finish("fail", following, waiting)
                self.assertEqual(event["kind"], "criteria")
                self.assertIn("- It sorts\n", event["text"])
                self.assertNotIn("- b", event["text"])
                self.assertNotIn("waiting", read_record(self.state, "A-1"))
        [event] = self.finish("pass")
        self.assertEqual(event["kind"], "review")

    def test_it_goes_back_a_limited_number_of_times_and_not_when_it_asks_a_person_or_wraps_up(self):
        self.runner.agent["max_auto_wakes"] = 2
        self.finish("fail")
        self.finish("fail", events=())
        self.assertEqual(self.finish("fail", events=()), [])
        self.assertIn("1 acceptance criteria still fail", read_record(self.state, "A-1")["waiting"])
        self.assertEqual(self.finish("fail", waiting="which column to sort by"), [])
        self.assertEqual(self.finish("fail", "respond", "MR review", (("cleanup", "Merged."),)), [])

    def steps(self, *left, models=None, choose=None):
        """Runs until the inbox is empty. Each run leaves the next (Next, Difficulty) of `left` in STATE.md.
        Returns the model, session and prompt of each run."""
        folder = Path(self.tmp.name) / "tickets" / "A-1"
        folder.mkdir(parents=True, exist_ok=True)
        models = {"work": "claude-opus-5-6", "review": "claude-haiku-5-5", **(models or {})}
        self.runner.agent.update(tickets_dir=str(folder.parent), models=models)
        if choose:
            self.runner.agent["choose"] = {
                "ranking": ["claude-fable-5-2", "claude-opus-5-6", "claude-sonnet-5-6"],
                **choose,
            }
        seen, states = [], iter(left)

        def run(template, prompt, session, chosen, *_, **__):
            seen.append((chosen.model, session, prompt))
            following, difficulty = next(states)
            (folder / "STATE.md").write_text(
                f"Stage: x\nNext: {following}\nWaiting on: nothing\nDifficulty: {difficulty}\n"
            )
            return Outcome(0, "{}")

        inbox.enqueue(self.state, "A-1", "start", "go")
        with mock.patch.object(self.runner, "_run", run):
            for _ in left:
                self.assertTrue(self.runner.once())
        return seen

    def test_an_easy_ticket_is_built_on_a_cheaper_model_in_the_session_that_triaged_it(self):
        seen = self.steps(("plan", "easy"), ("review", "easy"), choose={"by_difficulty": True})
        self.assertEqual([model for model, _, _ in seen], ["claude-opus-5-6", "claude-sonnet-5-6"])
        self.assertEqual(seen[0][1], seen[1][1])
        self.assertIn("does only readiness and triage", seen[0][2])
        self.assertNotIn("does only", seen[1][2])
        self.assertIn("That limit is over.", seen[1][2])
        record = read_record(self.state, "A-1")
        self.assertEqual(
            [(one["step"], one["model"], one["why"]) for one in record["worked"]],
            [
                ("triage", "claude-opus-5-6", ""),
                ("plan", "claude-sonnet-5-6", "easy ticket"),
                ("work", "claude-sonnet-5-6", "easy ticket"),
            ],
        )

    def test_a_run_that_leaves_everything_as_it_was_is_not_said_to_have_done_its_step(self):
        self.steps(("plan", "easy"), ("plan", "easy"), choose={"by_difficulty": True})
        self.assertEqual([one["step"] for one in read_record(self.state, "A-1")["worked"]], ["triage"])

    def test_a_plan_model_of_its_own_gets_its_own_run_and_hand_offs_use_up_no_wakes(self):
        self.runner.agent["max_auto_wakes"] = 1
        plans = {"triage": "claude-haiku-5-5", "plan": "claude-fable-5-2"}
        seen = self.steps(("plan", "medium"), ("build", "medium"), ("review", "medium"), models=plans)
        self.assertEqual([model for model, _, _ in seen], ["claude-haiku-5-5", "claude-fable-5-2", "claude-opus-5-6"])
        self.assertIn("do only plan and design", seen[1][2])
        for _, _, prompt in seen[1:]:
            self.assertIn("That limit is over.", prompt)
        self.assertNotIn("waiting", read_record(self.state, "A-1"))

    def test_with_the_defaults_one_run_does_every_step(self):
        [(model, _, prompt)] = self.steps(("review", "hard"))
        self.assertEqual(model, "claude-opus-5-6")
        self.assertNotIn("In this run, do only", prompt)
        self.assertNotIn("limit", prompt)

    def test_the_effort_goes_to_the_program_with_the_model(self):
        agent = {**self.runner.agent, "first": ["claude", "-p", "{prompt}"], "model_args": ["--model", "{model}"]}
        command = command_for(agent, "first", "A-1", "go", "S", Choice("claude-opus-5-6", "high"))
        self.assertEqual(command[-4:], ["--model", "claude-opus-5-6", "--effort", "high"])
        self.assertNotIn("--effort", command_for(agent, "first", "A-1", "go", "S", Choice("claude-opus-5-6")))

    def broken_run(self, text, events=(("continue", "Go on."),)):
        folder = Path(self.tmp.name) / "tickets" / "A-1"
        folder.mkdir(parents=True, exist_ok=True)
        self.runner.agent["tickets_dir"] = str(folder.parent)

        def run(*_):
            (folder / "STATE.md").write_text(f"{text}Run: {time.time()}\n")
            return Outcome(0, "{}"), "S"

        with mock.patch.object(self.runner, "_converse", run):
            for event in events:
                inbox.enqueue(self.state, "A-1", *event)
            self.assertTrue(self.runner.once())
        return [event["kind"] for _, event in inbox.pending(self.state, "A-1")]

    def test_a_run_that_loses_the_fields_of_state_md_is_told_once_and_then_a_person_is(self):
        comment = "[factory] the MR is open\n"
        self.assertEqual(self.broken_run(comment), ["fields"])
        self.assertNotIn("waiting", read_record(self.state, "A-1"))
        self.assertEqual(self.broken_run(comment, events=()), [])
        self.assertIn("A-1/STATE.md", read_record(self.state, "A-1")["waiting"])

    def test_fields_that_were_fixed_are_asked_for_again_the_next_time_they_are_lost(self):
        self.assertEqual(self.broken_run("Stage: build\n"), ["fields"])
        self.assertEqual(self.broken_run("Stage: build\nNext: done\nWaiting on: nothing\n", events=()), [])
        self.assertEqual(self.broken_run("Stage: build\n"), ["fields"])

    def test_any_one_of_the_three_fields_missing_is_reported_and_nothing_else_is_queued(self):
        lines = ["Stage: publish (pass)", "Next: review", "Waiting on: nothing"]
        for missing in lines:
            with self.subTest(missing):
                inbox.drop(self.state, "A-1")
                update_record(self.state, "A-1", lambda r: r.pop("told_fields", None))
                kept = "".join(f"{line}\n" for line in lines if line != missing)
                self.assertEqual(self.broken_run(kept), ["fields"])

    def test_a_run_told_once_that_still_says_what_is_next_goes_on(self):
        self.assertEqual(self.broken_run("Next: review\nWaiting on: nothing\n"), ["fields"])
        self.assertEqual(self.broken_run("Next: review\nWaiting on: nothing\n", events=()), ["review"])
        self.assertNotIn("waiting", read_record(self.state, "A-1"))

    def test_a_run_that_says_what_it_waits_for_needs_no_next(self):
        self.assertEqual(self.broken_run("Waiting on: which column to sort by\n"), [])
        self.assertEqual(read_record(self.state, "A-1")["waiting"], "which column to sort by")

    def test_no_run_may_merge_approve_or_close_even_with_older_settings(self):
        agent = {"first": ["claude", "--disallowedTools", "Agent,Bash(gh pr merge *)", "-p", "{prompt}"]}
        _, _, denied, *rest = command_for({**agent, "model_args": []}, "first", "A-1", "go", "S", Choice(""))
        self.assertEqual(rest, ["-p", "go"])
        rules = denied.split(",")
        self.assertEqual(rules[:2], ["Agent", "Bash(gh pr merge *)"])
        self.assertEqual(len(rules), len(set(rules)))
        shell = [rule[5:-1] for rule in rules if rule.startswith("Bash(")]
        for command, refused in {
            "glab mr merge 7": True,
            "glab api -X PUT projects/1/merge_requests/7/merge": True,
            "gh api -X PUT repos/o/r/pulls/7/merge -f x=y": True,
            "gh issue close 12": True,
            "curl -X POST https://jira/rest/api/2/issue/P-1/transitions -d x": True,
            "glab api projects/1/merge_requests/7/notes": False,
            "gh pr view 7": False,
        }.items():
            with self.subTest(command):
                self.assertEqual(any(fnmatch(command, rule) for rule in shell), refused)

    def test_review_findings_wait_for_ci_but_not_for_quiet(self):
        update_record(self.state, "A-1", lambda r: r.update(ci="running"))
        self.news(0, "findings")
        self.assertFalse(self.at(1))
        update_record(self.state, "A-1", lambda r: r.update(ci="passed"))
        self.assertTrue(self.at(2))

    def test_a_conflict_is_not_held_for_ci(self):
        update_record(self.state, "A-1", lambda r: r.update(ci="running"))
        self.news(0)
        self.assertFalse(self.at(3600))
        self.news(1, "conflict")
        self.assertTrue(self.at(2))

    def test_a_run_is_logged_with_whether_its_review_asked_for_changes(self):
        self.runner.agent.update(tickets_dir=self.tmp.name)
        folder = Path(self.tmp.name) / "A-1"
        folder.mkdir()

        def run(*_):
            (folder / "REVIEW.md").write_text('{"verdict": "changes_needed", "findings": []}')
            return Outcome(0, "{}"), "S"

        with mock.patch.object(self.runner, "_converse", run):
            inbox.enqueue(self.state, "A-1", "review", "go")
            self.assertTrue(self.runner.once())
        [logged] = [e for e in read_events(self.state, 0) if e["kind"] == "wake"]
        self.assertTrue(logged["major"])

    def test_the_difficulty_is_read_when_the_next_review_would_start(self):
        self.runner.agent.update(tickets_dir=self.tmp.name)
        path = Path(self.tmp.name) / "A-1" / "STATE.md"
        path.parent.mkdir()
        done = {"reviews": 1, "major": True}
        for said, may in (("easy", False), ("Easy (one file)", False), ("hard", True), ("unsure", True)):
            path.write_text(f"Difficulty: {said}\n")
            self.assertEqual(self.runner._may_review(done, []), may, said)
        path.write_text("Difficulty: easy\n")
        self.assertTrue(self.runner._may_review(done, [{"kind": "conflict"}]))

    def test_every_repo_the_agent_lists_is_tracked_if_it_has_an_address(self):
        self.runner.agent.update(tickets_dir=self.tmp.name)
        self.runner.projects = lambda: {"portal": "org/portal", "kit": "org/kit"}
        path = Path(self.tmp.name) / "A-1" / "STATE.md"
        path.parent.mkdir()
        for named, tracked, untracked in (
            ("portal, kitchen (new)", ["portal"], ["kitchen"]),
            ("none", ["portal"], []),
            ("portal, `kit` (its docs)", ["portal", "kit"], []),
            ("portal", ["portal", "kit"], []),
        ):
            path.write_text(f"Next: done\nWaiting on: nothing\nRepos: {named}\n")
            inbox.enqueue(self.state, "A-1", "start", "go")
            self.assertTrue(self.runner.once())
            record = read_record(self.state, "A-1")
            self.assertEqual((record["repos"], record["untracked"]), (tracked, untracked))

    def test_the_run_text_names_the_tickets_branch_only_repos(self):
        self.runner.branch_only = lambda: ["billing", "payroll"]
        update_record(self.state, "A-1", lambda r: r.update(repos=["portal", "payroll"]))
        inbox.enqueue(self.state, "A-1", "start", "go")
        self.runner.once()
        prompt = self.calls()[0][-1]
        self.assertIn("Branch-only repos of A-1: payroll. There, push the branch and open no MR", prompt)
        self.assertIn("The same holds for billing, if A-1 turns out to change one.", prompt)
        self.assertNotIn("board choice", prompt)

    def test_the_run_text_names_the_halted_repos_and_the_choice_when_the_ticket_names_none(self):
        self.runner.halted, self.runner.scope = lambda: ["billing"], lambda: ["billing", "portal"]
        for repos, told in (([], True), (["portal"], False)):
            update_record(self.state, "A-1", lambda r, repos=repos: r.update(repos=repos))
            inbox.enqueue(self.state, "A-1", "start", "go")
            self.runner.once()
            prompt = self.calls()[-1][-1]
            self.assertIn("A person halted billing. Change, push and open nothing there.", prompt)
            self.assertEqual("A-1 names no repo. Choose from its text" in prompt, told)

    def test_a_repo_it_worked_in_is_tracked_though_its_state_does_not_list_it(self):
        self.runner.workspace = Path(self.tmp.name)
        self.runner.projects = lambda: {"payroll": "web/payroll"}
        for name in ("payroll", "a-copy"):
            (Path(self.tmp.name) / "worktrees" / "A-1" / name / ".git").mkdir(parents=True)
        update_record(self.state, "A-1", lambda r: r.update(repos=[]))
        inbox.enqueue(self.state, "A-1", "start", "go")
        self.assertTrue(self.runner.once())
        record = read_record(self.state, "A-1")
        self.assertEqual((record["repos"], record.get("untracked") or []), (["payroll"], []))

    def test_the_run_text_names_a_repos_target_branch(self):
        self.runner.targets = lambda: {"portal": "next"}
        inbox.enqueue(self.state, "A-1", "start", "go")
        self.runner.once()
        self.assertIn("The target branch of portal is next, not its default branch", self.calls()[0][-1])

    def test_a_reviewer_is_told_what_to_compare_with_and_where_not_to_merge(self):
        self.runner.targets = lambda: {"portal": "next"}
        self.runner.workspace = Path(self.tmp.name)
        inbox.enqueue(self.state, "A-1", "review", "go")
        self.runner.once()
        prompt = self.calls()[0][-1]
        self.assertIn("read the change as origin/next...HEAD, and merge nothing", prompt)
        self.assertNotIn("merge that one in", prompt)
        self.assertIn(f"are in {Path(self.tmp.name).absolute()}.", prompt)

    def test_a_review_without_a_verdict_is_told_so_when_it_runs_again(self):
        self.runner.agent["tickets_dir"] = self.tmp.name
        folder = Path(self.tmp.name) / "A-1"
        folder.mkdir()
        (folder / "STATE.md").write_text("Next: review\nWaiting on: nothing\n")
        inbox.enqueue(self.state, "A-1", "review", "go")
        self.runner.once()
        record = update_record(self.state, "A-1", lambda r: r.pop("retry_at"))
        self.assertEqual((record["failures"], record["last_error"]), (1, "The review left no verdict in REVIEW.md"))
        self.assertNotIn("left no verdict", self.calls()[0][-1])
        self.runner.once()
        self.assertIn("don't repeat it: write its verdict there", self.calls()[1][-1])

    def test_a_review_is_still_told_it_left_no_verdict_after_a_retry_that_failed(self):
        self.runner.agent["tickets_dir"] = self.tmp.name
        folder = Path(self.tmp.name) / "A-1"
        folder.mkdir()
        (folder / "STATE.md").write_text("Next: review\nWaiting on: nothing\n")
        inbox.enqueue(self.state, "A-1", "review", "go")
        self.runner.once()
        update_record(self.state, "A-1", lambda r: r.pop("retry_at"))
        with mock.patch.object(self.runner, "_converse", return_value=(Outcome(1, stderr="boom"), "S")):
            self.runner.once()
        update_record(self.state, "A-1", lambda r: r.pop("retry_at"))
        self.runner.once()
        self.assertIn("left no verdict", self.calls()[-1][-1])

    def test_a_review_still_to_come_is_dropped_once_a_person_merged(self):
        update_record(self.state, "A-1", lambda r: r.update(mrs="merged", failures=3, last_error="x"))
        inbox.enqueue(self.state, "A-1", "review", "go")
        self.assertFalse(self.runner.once())
        record = read_record(self.state, "A-1")
        self.assertEqual((record["waiting"], record.get("failures"), self.calls()), ("MR review", None, []))
        self.assertEqual(inbox.pending(self.state, "A-1"), [])

    def test_a_review_is_kept_while_a_change_may_still_be_unmerged(self):
        for name, record, watch in (
            ("not looked at since the last run", {"ci": "unknown"}, {}),
            ("a branch without an MR", {}, {"branches": {"payroll:ai/A-1": "u"}}),
        ):
            with self.subTest(name):
                write_record(self.state, "A-1", {"key": "A-1", "mrs": "merged", **record})
                write_watch(self.state, "A-1", watch)
                inbox.enqueue(self.state, "A-1", "review", "go")
                self.assertTrue(self.runner.once())

    def test_an_mr_chosen_on_the_board_counts_as_asking_for_it(self):
        self.runner.branch_only = lambda: ["payroll"]
        delivery = recurring.recurring_dir(self.state, "delivery")
        delivery.mkdir(parents=True, exist_ok=True)
        (delivery / "A-1.json").write_text('{"delivery": "mr"}')
        inbox.enqueue(self.state, "A-1", "start", "go")
        self.runner.once()
        prompt = self.calls()[0][-1]
        self.assertIn("Branch-only repos: payroll. If A-1 changes one", prompt)
        self.assertIn(
            "For an MR in a branch-only repo that a person asked for, pass --asked to factory.tool open-mr. The board"
            " choice above is that ask.",
            prompt,
        )

    def test_a_ticket_without_its_clones_is_retried_and_no_agent_starts(self):
        self.runner.workspace = Path(self.tmp.name)
        update_record(self.state, "A-1", lambda r: r.update(repos=["portal"]))
        clone = Path(self.tmp.name) / "repos" / "portal" / ".git"
        clone.mkdir(parents=True)
        inbox.enqueue(self.state, "A-1", "start", "go")
        self.assertTrue(self.runner.once())
        record = read_record(self.state, "A-1")
        self.assertIn("portal could not be cloned for A-1", record["last_error"])
        self.assertEqual((record["failures"], "sessions" in record), (1, False))
        self.assertEqual(len(inbox.pending(self.state, "A-1")), 1)
        self.assertFalse(self.runner.once())

    def test_waits_while_every_awake_slot_is_taken(self):
        inbox.enqueue(self.state, "A-1", "start", "go")
        write_record(self.state, "A-2", {"key": "A-2", "heartbeat": time.time()})
        with turns.take(self.state, "A-2", "", 1, 0):
            self.assertFalse(self.runner.once())
            self.assertEqual(len(inbox.pending(self.state, "A-1")), 1)
        self.assertTrue(self.runner.once())

    def test_forever_exits_once_the_ticket_is_retired(self):
        (self.state / "sessions" / "A-1.json").unlink()
        self.runner.forever()
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
