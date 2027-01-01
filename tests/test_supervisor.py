import fcntl
import io
import json
import re
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

from factory import ci, found, inbox, supervisor
from factory.claims import CLAIM, RELEASED, claim_text
from factory.lifecycle import ATTENTION, PASSED
from factory.remote import NotFound
from factory.shared import Action
from factory.store import (
    Halt,
    factory_id,
    finished,
    naps_path,
    read_events,
    read_record,
    read_watch,
    update_record,
    write_record,
    write_watch,
)
from factory.supervisor import Supervisor
from factory.tracker import CLAIMED, READY, UNRANKED, FileTracker, Scope, ServiceError

ME = "me"


def scope(mode="mine", projects=("A",), repos=("portal", "billing")):
    return Scope(mode, ME, frozenset(projects), frozenset(repos))


class RecordingLauncher:
    def __init__(self):
        self.calls = []

    def start(self, key):
        self.calls.append(("start", key))

    def stop(self, key):
        self.calls.append(("stop", key))

    def restart(self, key):
        self.calls.append(("restart", key))


class SupervisorCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.tracker_path = self.dir / "tracker.json"
        self.write_tickets({
            "A-1": {"repo": "portal", "labels": [READY], "assignee": ME},
            "A-2": {"repo": "billing", "labels": [READY], "assignee": ME},
            "A-3": {"repo": "portal", "labels": ["other"], "assignee": ME},
        })
        self.tracker = FileTracker(self.tracker_path, ME)
        self.launcher = RecordingLauncher()
        self.sv = self.make(scope())

    def make(self, sc, max_tickets=1):
        return Supervisor(
            self.tracker, self.launcher, self.dir / "state", max_tickets=max_tickets, lease_minutes=60, scope=sc
        )

    def tearDown(self):
        self.tmp.cleanup()

    def write_tickets(self, tickets):
        self.tracker_path.write_text(json.dumps({"tickets": tickets}))

    def tickets(self):
        return json.loads(self.tracker_path.read_text())["tickets"]

    def reconcile(self, now, sv=None):
        sv = sv or self.sv
        actions = sv.plan(now=now)
        sv.apply(actions, now=now)
        return [(a.kind, a.key) for a in actions]


class ReleaseTest(SupervisorCase):
    def setUp(self):
        super().setUp()
        self.sv = self.make(scope(), max_tickets=5)
        self.reconcile(time.time())

    def turn(self, down):
        self.tracker_path.write_text(
            json.dumps(
                {"tickets": json.loads(self.tracker_path.read_text())["tickets"], "down": "Jira" if down else ""}
            )
        )

    def test_it_tells_the_ticket_and_only_a_person_claims_it_again(self):
        self.sv.release("A-1")
        ticket = self.tickets()["A-1"]
        self.assertNotIn(CLAIMED, ticket["labels"])
        self.assertEqual(ticket["comments"][-1]["text"], "[factory] released: a person released it.")
        self.assertEqual(self.launcher.calls[-1], ("stop", "A-1"))
        self.assertEqual(self.reconcile(time.time()), [("skip", "A-1")])
        self.assertEqual(list(self.sv.running()), ["A-2"])
        self.sv.claim("A-1")
        self.assertEqual(sorted(self.sv.running()), ["A-1", "A-2"])

    def test_a_release_takes_the_status_off_its_mr_and_an_old_one_off_the_ticket(self):
        data = self.tickets()
        data["A-1"]["mrs"] = [{"repo": "portal", "number": 1, "sha": "a", "labels": [PASSED]}]
        data["A-1"]["labels"].append(ATTENTION)
        self.tracker_path.write_text(json.dumps({"tickets": data}))
        self.sv.release("A-1")
        ticket = self.tickets()["A-1"]
        self.assertEqual((ticket["labels"], ticket["mrs"][0]["labels"]), ([READY], []))

    def test_an_mr_that_can_not_be_labelled_holds_up_nothing(self):
        update_record(self.sv.state, "A-1", lambda r: r.update(asked="waiting:x"))
        with mock.patch.object(self.sv.tracker, "mark", side_effect=ServiceError("GitHub denied access")):
            self.assertIn(("clear", "A-1"), self.reconcile(time.time()))
            self.assertNotIn("asked", read_record(self.sv.state, "A-1"))
            self.sv.release("A-1")
        ticket = self.tickets()["A-1"]
        self.assertNotIn(CLAIMED, ticket["labels"])
        self.assertEqual(ticket["comments"][-1]["text"], "[factory] released: a person released it.")

    def test_a_release_is_said_once_and_done_though_its_mrs_can_not_be_listed(self):
        """A damaged record can't be read for the ticket's repos either."""
        for damaged, error in ((False, NotFound("portal")), (True, None)):
            key = "A-2" if damaged else "A-1"
            path = self.sv.state / "sessions" / f"{key}.json"
            if damaged:
                path.write_text("{ half")

            def listing(key, status, error=error):
                raise error or ValueError(read_record(self.sv.state, key))

            with self.subTest(key), mock.patch.object(self.sv.tracker, "mark", side_effect=listing):
                self.sv.release(key)
                self.sv.errors = []
                self.reconcile(time.time())
                said = [c["text"] for c in self.tickets()[key]["comments"]]
                self.assertEqual(said.count("[factory] released: a person released it."), 1)
                self.assertFalse(path.exists())

    def test_a_tracker_that_is_down_is_told_once_it_is_back(self):
        self.turn(down=True)
        self.sv.release("A-1")
        self.assertEqual(
            self.sv.problems, [{"key": "A-1", "text": "Jira did not answer", "service": "Jira", "since": 0}]
        )
        self.assertEqual(read_record(self.sv.state, "A-1")["stopped"], "a person released it")
        self.turn(down=False)
        self.reconcile(time.time())
        self.assertEqual(self.tickets()["A-1"]["comments"][-1]["text"], "[factory] released: a person released it.")
        self.assertEqual(read_record(self.sv.state, "A-1"), {})

    def test_a_damaged_ticket_is_released_or_the_person_hears_why_not(self):
        path = self.sv.state / "sessions" / "A-1.json"
        path.write_text("{ half")
        self.turn(down=True)
        with self.assertRaisesRegex(SystemExit, "Jira did not answer"):
            self.sv.release("A-1")
        self.assertTrue(path.exists())
        self.turn(down=False)
        self.sv.errors = []
        self.sv.release("A-1")
        self.assertFalse(path.exists())
        self.assertNotIn(CLAIMED, self.tickets()["A-1"]["labels"])

    def test_a_ticket_the_factory_does_not_hold_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "holds no claim on A-3"):
            self.sv.release("A-3")

    def test_each_pass_saves_when_it_ran_and_what_went_wrong(self):
        data = self.tickets()
        data["A-1"]["unreachable"] = True
        self.write_tickets(data)
        self.sv.reconcile()
        health = json.loads((self.sv.state / "health.json").read_text())
        self.assertAlmostEqual(health["at"], time.time(), delta=60)
        self.assertEqual(
            {(p["key"], p["text"]) for p in health["problems"]}, {("A-1", "Jira did not answer about this ticket")}
        )
        self.sv.reconcile()
        again = json.loads((self.sv.state / "health.json").read_text())
        self.assertEqual([p["since"] for p in again["problems"]], [p["since"] for p in health["problems"]])
        self.assertLess(again["problems"][0]["since"], again["at"])
        data["A-1"]["unreachable"] = False
        self.write_tickets(data)
        self.sv.reconcile()
        self.assertEqual(json.loads((self.sv.state / "health.json").read_text())["problems"], [])

    def test_clean_up_only_touches_a_closed_ticket_that_is_no_longer_tracked(self):
        task = {"at": 1, "reason": "closed", "mrs": {}}
        (self.dir / "state" / "cleanup").mkdir(parents=True)
        (self.dir / "state" / "cleanup" / "A-1.json").write_text(json.dumps(task))
        self.sv.tickets_dir = self.dir / "tickets"
        (self.dir / "state" / "sessions" / "A-1.json").unlink(missing_ok=True)
        with self.assertRaisesRegex(SystemExit, "open again"):
            self.sv.cleanup("A-1")
        self.write_tickets({"A-1": {"repo": "portal", "closed": True}})
        write_record(self.sv.state, "A-1", {"key": "A-1"})
        with self.assertRaisesRegex(SystemExit, "still tracked"):
            self.sv.cleanup("A-1")
        (self.dir / "state" / "sessions" / "A-1.json").unlink()
        self.assertEqual(self.sv.cleanup("A-1").kept, [])
        with self.assertRaisesRegex(SystemExit, "no cleanup task"):
            self.sv.cleanup("A-1")

    def test_a_finished_ticket_stays_on_the_list_after_its_cleanup(self):
        data = self.tickets()
        data["A-1"].update(closed=True, title="Fix it")
        self.write_tickets(data)
        self.reconcile(time.time())
        self.sv.cleaned("A-1")
        self.assertEqual([t["key"] for t in finished(self.sv.state)], ["A-1"])


class UpNextTest(SupervisorCase):
    def setUp(self):
        super().setUp()
        self.write_tickets({
            f"A-{n}": {"repo": "portal", "labels": [READY], "assignee": ME, "title": f"T{n}", **more}
            for n, more in ((1, {}), (2, {"priority": "Low"}), (3, {"priority": "Highest"}), (4, {"priority": "High"}))
        })
        self.sv = Supervisor(
            self.tracker, self.launcher, self.dir / "state", max_tickets=2, scope=scope(), auto_claim=False
        )

    def saved(self):
        return json.loads((self.sv.state / "up-next.json").read_text())

    def test_a_pass_claims_nothing_and_lists_the_most_urgent_first(self):
        self.assertEqual(self.sv.reconcile(), [])
        self.assertEqual(self.launcher.calls, [])
        self.assertEqual(
            [(t["key"], t["priority"]) for t in self.saved()["tickets"]],
            [("A-3", "Highest"), ("A-4", "High"), ("A-2", "Low"), ("A-1", "")],
        )

    def test_claiming_automatically_takes_the_most_urgent_ones(self):
        self.assertEqual(self.reconcile(0, self.make(scope(), max_tickets=2)), [("start", "A-3"), ("start", "A-4")])

    def test_picking_one_claims_it_and_starts_its_agent(self):
        self.sv.claim("A-2")
        self.assertEqual(self.launcher.calls, [("start", "A-2")])
        self.assertIn(CLAIMED, self.tickets()["A-2"]["labels"])
        self.assertEqual([e["kind"] for _, e in inbox.pending(self.sv.state, "A-2")], ["start"])
        self.sv.reconcile()
        self.assertEqual([t["key"] for t in self.saved()["tickets"]], ["A-3", "A-4", "A-1"])

    def test_a_pick_that_can_not_start_says_why_and_claims_nothing(self):
        tickets = self.tickets()
        tickets["A-1"]["labels"] = []
        tickets["A-2"]["ai_branch"] = True
        tickets["A-4"]["assignee"] = "bob"
        self.write_tickets(tickets)
        self.sv.set_halt(Halt(tickets=["A-3"]))
        for key, why in (
            ("A-1", "not up next"),
            ("A-2", "branch or MR already exists"),
            ("A-3", "halted"),
            ("A-4", "outside the factory's scope"),
            ("A-9", "does not exist"),
        ):
            with self.subTest(key), self.assertRaisesRegex(SystemExit, why):
                self.sv.claim(key)
        self.assertEqual((self.launcher.calls, self.tickets()), ([], tickets))

    def test_a_ticket_waits_until_the_ones_it_names_are_closed(self):
        tickets = self.tickets()
        tickets["A-3"]["text"] = "Sort it\n\n**Waits for:** #1, A-9 and A-3"
        tickets["A-4"]["text"] = "This waits for nobody: A-1 is only mentioned"
        self.write_tickets(tickets)
        self.sv.reconcile()
        held = "A-1, A-9 (which does not exist)"
        self.assertEqual(
            {t["key"]: ", ".join(t["waits_for"]) for t in self.saved()["tickets"]},
            {"A-3": held, "A-4": "", "A-2": "", "A-1": ""},
        )
        with self.assertRaisesRegex(SystemExit, re.escape(f"it waits for {held} to be closed")):
            self.sv.claim("A-3")
        self.assertEqual((self.launcher.calls, self.tickets()), ([], tickets))
        self.assertEqual(
            [a[:2] for a in self.reconcile(0, self.make(scope(), max_tickets=1))], [("skip", "A-3"), ("start", "A-4")]
        )

    def test_a_ticket_waits_for_what_the_trackers_own_links_say_blocks_it(self):
        tickets = self.tickets()
        tickets["A-3"].update(text="Waits for: A-1", blocked_by=["A-1", "A-2", "A-4"])
        tickets["A-4"]["closed"] = True
        self.write_tickets(tickets)
        self.sv.reconcile()
        self.assertEqual({t["key"]: t["waits_for"] for t in self.saved()["tickets"]}["A-3"], ["A-1", "A-2"])
        tickets = self.tickets()
        tickets["A-3"]["text"] = ""
        self.write_tickets(tickets)
        with self.assertRaisesRegex(SystemExit, "it waits for A-1, A-2 to be closed"):
            self.sv.claim("A-3")
        self.assertNotIn(CLAIMED, self.tickets()["A-3"]["labels"])

    def test_links_that_can_not_be_read_hold_the_ticket_back(self):
        down = ServiceError("GitLab did not answer")
        refused = self.assertRaisesRegex(SystemExit, "tickets that can't be read now")
        with mock.patch.object(self.sv.tracker, "blockers", side_effect=down), refused:
            self.sv.claim("A-3")
        self.assertEqual(self.launcher.calls, [])

    def test_a_blocker_only_a_fresh_look_shows_stops_the_claim(self):
        with mock.patch.object(self.sv.tracker, "blockers", lambda ticket, fresh=False: ["A-9"] if fresh else []):
            actions = self.reconcile(0, self.make(scope(), max_tickets=1))
        self.assertEqual({a[0] for a in actions}, {"skip"})
        self.assertEqual(self.launcher.calls, [])

    def test_a_ticket_that_waited_can_be_claimed_once_the_other_is_closed(self):
        tickets = self.tickets()
        tickets["A-3"]["text"] = "Waits for: A-1"
        tickets["A-1"]["unreachable"] = True
        self.write_tickets(tickets)
        with self.assertRaisesRegex(SystemExit, "can't be read now"):
            self.sv.claim("A-3")
        tickets["A-1"].update(unreachable=False, closed=True)
        self.write_tickets(tickets)
        self.sv.claim("A-3")
        self.assertEqual(self.launcher.calls, [("start", "A-3")])

    def test_a_pick_someone_else_has_says_who(self):
        tickets = self.tickets()
        tickets["A-1"].update(
            labels=[READY, CLAIMED],
            comments=[
                {"at": time.time(), "author": "bob", "text": f"{CLAIM} bob's factory agent is taking this ticket."}
            ],
        )
        tickets["A-2"]["labels"] = [READY, CLAIMED]
        self.write_tickets(tickets)
        for key, why in (("A-1", "^bob already claimed A-1$"), ("A-2", "^someone else already claimed A-2$")):
            with self.subTest(key), self.assertRaisesRegex(SystemExit, why):
                self.sv.claim(key)
        self.assertEqual(self.tickets(), tickets)

    def test_the_list_is_made_again_only_when_it_is_old(self):
        self.sv.reconcile()
        tickets = self.tickets()
        del tickets["A-3"]
        self.write_tickets(tickets)
        self.sv.refresh_up_next(60)
        self.assertEqual(len(self.saved()["tickets"]), 4)
        path = self.sv.state / "up-next.json"
        path.write_text(json.dumps({**self.saved(), "at": time.time() - 61}))
        self.sv.refresh_up_next(60)
        self.assertEqual([t["key"] for t in self.saved()["tickets"]], ["A-4", "A-2", "A-1"])
        self.assertAlmostEqual(self.saved()["at"], time.time(), delta=30)

    def test_a_pick_past_the_limit_is_refused(self):
        self.sv.claim("A-1")
        self.sv.claim("A-2")
        with self.assertRaisesRegex(SystemExit, "already tracked"):
            self.sv.claim("A-1")
        with self.assertRaisesRegex(SystemExit, "already holds 2"):
            self.sv.claim("A-3")

    def test_the_providers_answer_is_kept_until_it_gives_a_new_one(self):
        answer = self.dir / "answer"
        self.sv.limits = {"command": ["cat", str(answer)], "models": {"opus-id": "Opus 5.5"}}
        answer.write_text(
            '[{"model": "sonnet", "left": 1, "limit": 9}, {"model": "opus-id", "left": 212, "limit": 300}]'
        )
        self.sv.reconcile()
        path = self.sv.state / "limits.json"
        first = path.read_text()
        self.assertEqual(
            json.loads(first)["models"],
            [
                {
                    "model": "opus-id",
                    "name": "Opus 5.5",
                    "chosen": True,
                    "shares": [],
                    "limits": [{"unit": "requests", "per": "", "limit": 300, "left": 212}],
                },
                {
                    "model": "sonnet",
                    "name": "sonnet",
                    "chosen": False,
                    "shares": [],
                    "limits": [{"unit": "requests", "per": "", "limit": 9, "left": 1}],
                },
            ],
        )
        for bad in ("no JSON", "[]", '[{"model": "opus-id"}]', '[{"model": "opus-id", "left": 1, "limit": 0}]', "7"):
            with self.subTest(bad):
                answer.write_text(bad)
                self.sv.errors = []
                self.sv.reconcile()
                self.assertIn("asking the provider for its limits", self.sv.errors[0])
                self.assertEqual(path.read_text(), first)

    def test_the_provider_is_not_asked_more_often_than_the_settings_say(self):
        asked = self.dir / "asked"
        self.sv.limits = {"command": ["sh", "-c", f"echo x >> {asked}; echo '[]'"], "every_minutes": 5}
        for minutes, times in ((100, 1), (104, 1), (105, 2)):
            self.sv.reports.save_limits(self.sv.limits, minutes * 60)
            self.assertEqual(len(asked.read_text().split()), times)
        self.sv.limits["command"] = ["sh", "-c", f"echo x >> {asked}; exit 1"]
        for minutes, times in ((110, 3), (112, 3)):
            self.sv.reports.save_limits(self.sv.limits, minutes * 60)
            self.assertEqual(len(asked.read_text().split()), times)


class LifecycleTest(SupervisorCase):
    def test_plan_alone_changes_nothing(self):
        self.assertEqual([(a.kind, a.key) for a in self.sv.plan(now=0)], [("start", "A-1")])
        self.assertEqual(self.launcher.calls, [])
        self.assertNotIn(CLAIMED, self.tickets()["A-1"]["labels"])

    def test_starts_one_agent_and_claims_it(self):
        self.assertEqual(self.reconcile(0), [("start", "A-1")])
        ticket = self.tickets()["A-1"]
        self.assertIn(CLAIMED, ticket["labels"])
        self.assertTrue(ticket["comments"][0]["text"].startswith(CLAIM))
        self.assertEqual(self.reconcile(10), [])
        self.assertEqual(self.launcher.calls, [("start", "A-1")])

    def test_a_claimed_ticket_has_its_title_before_the_first_poll(self):
        data = self.tickets()
        data["A-1"].update(title="Fix the footer", priority="High")
        self.write_tickets(data)
        self.reconcile(0)
        watch = read_watch(self.sv.state, "A-1")
        self.assertEqual((watch["title"], watch["priority"]), ("Fix the footer", "High"))

    def test_claim_queues_a_start_event_and_retire_clears_the_inbox(self):
        self.reconcile(0)
        self.assertEqual([e["kind"] for _, e in inbox.pending(self.sv.state, "A-1")], ["start"])
        self.sv.prompt("A-1", "please also update the README")
        self.assertEqual(len(inbox.pending(self.sv.state, "A-1")), 2)
        data = self.tickets()
        data["A-1"].update(merged=True, closed=True)
        self.write_tickets(data)
        self.reconcile(1)
        self.assertEqual(inbox.pending(self.sv.state, "A-1"), [])

    def test_prompt_needs_a_lingering_agent(self):
        with self.assertRaises(SystemExit):
            self.sv.prompt("A-3", "hello")

    def test_skips_claimed_unready_and_already_branched_tickets(self):
        self.write_tickets({
            "A-1": {"repo": "portal", "assignee": ME, "labels": [READY, CLAIMED]},
            "A-2": {"repo": "portal", "assignee": ME, "labels": []},
            "A-4": {"repo": "portal", "assignee": ME, "labels": [READY], "ai_branch": True},
            "A-5": {"repo": "portal", "assignee": ME, "labels": [READY]},
        })
        self.assertEqual(self.reconcile(0), [("skip", "A-4"), ("start", "A-5")])

    def test_expired_lease_restarts_and_keeps_the_claim(self):
        self.reconcile(0)
        self.sv.heartbeat("A-1", now=1800)
        self.assertEqual(self.reconcile(3000), [])
        self.assertEqual(self.reconcile(1800 + 3601), [("restart", "A-1")])
        self.assertIn(CLAIMED, self.tickets()["A-1"]["labels"])
        self.assertEqual(self.launcher.calls[-1], ("restart", "A-1"))
        self.assertEqual(self.sv.running().keys(), {"A-1"})

    def test_time_the_computer_slept_does_not_count_as_silence(self):
        self.reconcile(0)
        self.sv.heartbeat("A-1", now=1800)
        naps_path(self.sv.state).write_text("[[100, 1500], [1900, 9000]]")
        self.assertEqual(self.reconcile(9000 + 3400), [])
        self.assertEqual(self.reconcile(9000 + 3601), [("restart", "A-1")])

    def test_restarts_that_never_come_back_flag_the_ticket_once_and_keep_it(self):
        self.reconcile(0)
        kinds = [self.reconcile(t)[0][0] for t in (4000, 8000, 12000, 16000)]
        self.assertEqual(kinds, ["restart", "restart", "restart", "flag"])
        self.assertEqual(self.reconcile(20000), [])
        ticket = self.tickets()["A-1"]
        self.assertEqual(sorted(ticket["labels"]), [CLAIMED, READY])
        self.assertIn("did not come back after 3 restarts", ticket["comments"][-1]["text"])

    def test_an_agent_that_dies_right_after_each_restart_is_flagged(self):
        self.reconcile(0)
        kinds = []
        for t in (4000, 8000, 12000, 16000):
            kinds.append(self.reconcile(t)[0][0])
            self.sv.heartbeat("A-1", now=t + 1)
        self.assertEqual(kinds, ["restart", "restart", "restart", "flag"])

    def test_staying_up_for_a_lease_after_a_restart_resets_the_count(self):
        self.reconcile(0)
        self.reconcile(4000)
        self.reconcile(8000)
        self.sv.heartbeat("A-1", now=8000 + 3601)
        self.assertEqual(self.reconcile(20000), [("restart", "A-1")])
        self.assertEqual(self.sv.running()["A-1"]["restarts"], 1)

    def test_removing_ai_claimed_stops_the_agent_and_frees_the_slot(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["labels"].remove(CLAIMED)
        self.write_tickets(data)
        self.assertEqual(self.reconcile(1), [("stop", "A-1"), ("start", "A-2")])
        self.assertIn(("stop", "A-1"), self.launcher.calls)

    def test_retires_only_when_merged_and_closed(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["merged"] = True
        self.write_tickets(data)
        self.assertEqual(self.reconcile(1), [])
        data["A-1"]["closed"] = True
        self.write_tickets(data)
        self.assertEqual(self.reconcile(2), [("retire", "A-1"), ("start", "A-2")])
        self.assertEqual(self.sv.running().keys(), {"A-2"})

    def merge(self, **record):
        """Merge and close A-1 after its agent built it, and plan the pass that sees it."""
        self.reconcile(0)
        update_record(self.sv.state, "A-1", lambda r: r.update(sessions={"work": "S"}, waiting="MR review", **record))
        data = self.tickets()
        data["A-1"].update(closed=True, merged=True)
        self.write_tickets(data)
        return [a for a in self.reconcile(1) if a[1] == "A-1"]

    def test_a_merged_ticket_is_kept_until_its_agent_has_run_once_more(self):
        self.assertEqual(self.merge(), [("wrap", "A-1")])
        self.assertEqual([e["kind"] for _, e in inbox.pending(self.sv.state, "A-1")], ["start", "cleanup"])
        self.assertEqual(self.reconcile(2), [])
        update_record(self.sv.state, "A-1", lambda r: r.update(wrapped=True, waiting="your go-ahead"))
        self.assertEqual(self.reconcile(3), [("flag", "A-1")])
        self.assertEqual(self.reconcile(4), [])
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="MR review"))
        self.assertIn(("retire", "A-1"), self.reconcile(5))

    def test_a_merged_tickets_last_run_can_not_hold_it_for_ever(self):
        for name, now, record in (("too long", 4 * 3600 + 2, {}), ("keeps failing", 2, {"failures": 5})):
            with self.subTest(name):
                self.setUp()
                self.assertEqual(self.merge(), [("wrap", "A-1")])
                update_record(self.sv.state, "A-1", lambda r, now=now, record=record: r.update(heartbeat=now, **record))
                self.assertIn(("retire", "A-1"), self.reconcile(now))

    def test_a_merged_ticket_whose_agent_may_not_run_is_retired_at_once(self):
        for record in ({"halted": True}, {"driver": "person"}):
            with self.subTest(record):
                self.setUp()
                self.reconcile(0)
                self.sv.set_halt(Halt(tickets=["A-1"] if "halted" in record else []))
                self.assertEqual(self.merge(**record), [("retire", "A-1")])

    def all_merged(self, branches=None, **record):
        self.sv.finish_merged = True
        self.reconcile(0)
        inbox.drop(self.sv.state, "A-1")
        facts = {"waiting": "MR review", "mrs": "merged", "ci": None, "sessions": {"work": "S"}, "heartbeat": 1}
        update_record(self.sv.state, "A-1", lambda r: r.update({**facts, **record}))
        write_watch(self.sv.state, "A-1", {**read_watch(self.sv.state, "A-1"), "branches": branches or {}})
        return self.steps(1)

    def steps(self, now):
        return [kind for kind, key in self.reconcile(now) if key == "A-1"]

    def test_the_agent_of_a_merged_ticket_finishes_and_the_ticket_stays_open(self):
        self.assertEqual(self.all_merged(), ["wrap"])
        self.assertEqual(self.steps(2), [])
        inbox.drop(self.sv.state, "A-1")
        update_record(self.sv.state, "A-1", lambda r: r.update(wrapped=True, ci="unknown"))
        self.assertEqual(self.steps(3), [])
        update_record(self.sv.state, "A-1", lambda r: r.update(ci=None))
        self.assertEqual(self.steps(4), ["retire"])
        self.assertIn(("stop", "A-1"), self.launcher.calls)
        ticket = self.tickets()["A-1"]
        self.assertFalse(ticket.get("closed"))
        self.assertIn(CLAIMED, ticket["labels"])
        self.assertIn("a person closes it", ticket["comments"][-1]["text"])
        self.assertEqual(self.steps(5), [])
        self.sv.tickets_dir = self.dir / "tickets"
        self.assertEqual([k["what"] for k in self.sv.cleanup("A-1").kept], ["branch ai/A-1 in portal"])

    def test_a_ticket_is_not_finished_while_something_is_still_to_be_done(self):
        for name, setup in {
            "a branch without an MR": {"branches": {"billing ai/A-1": ""}},
            "waits for an answer": {"waiting": "which column to sort by"},
            "a person drives": {"driver": "person"},
        }.items():
            with self.subTest(name):
                self.setUp()
                self.assertNotIn("wrap", self.all_merged(**setup))
                self.assertNotIn("retire", self.steps(2))

    def test_an_agent_that_ended_and_waits_for_nothing_finishes_once_its_inbox_is_empty(self):
        self.assertNotIn("wrap", self.all_merged(waiting="an answer", last_wake=1))
        update_record(self.sv.state, "A-1", lambda r: r.pop("waiting"))
        inbox.enqueue(self.sv.state, "A-1", "comment", "one more thing")
        self.assertNotIn("wrap", self.steps(2))
        inbox.drop(self.sv.state, "A-1")
        self.assertIn("wrap", self.steps(3))

    def test_a_comment_after_the_merge_is_answered_before_the_ticket_is_let_go(self):
        self.all_merged()
        update_record(self.sv.state, "A-1", lambda r: r.update(wrapped=True))
        self.assertEqual(self.steps(2), [])
        inbox.drop(self.sv.state, "A-1")
        self.assertEqual(self.steps(3), ["retire"])

    def test_clean_up_runs_by_itself_once_and_only_after_a_merge(self):
        self.sv.tickets_dir = self.dir / "tickets"
        folder = self.dir / "state" / "cleanup"
        folder.mkdir(parents=True)
        self.write_tickets({key: {"repo": "portal", "closed": True} for key in ("A-1", "A-2", "A-3")})
        for key, task in {
            "A-1": {"reason": "merged and closed"},
            "A-2": {"reason": "closed without a merge"},
            "A-3": {"reason": "merged and closed", "kept": [{"what": "x", "computer": "c", "why": "y"}]},
        }.items():
            (folder / f"{key}.json").write_text(json.dumps({"at": 1, "mrs": {}, **task}))
        self.sv.reconcile()
        self.assertEqual(len(list(folder.glob("*.json"))), 3)
        self.sv.finish_merged = True
        self.sv.reconcile()
        self.assertEqual(sorted(p.stem for p in folder.glob("*.json")), ["A-2", "A-3"])

    def test_a_closed_ticket_leaves_a_cleanup_task_until_a_person_is_done(self):
        self.reconcile(0)
        (self.sv.state / "watch").mkdir(exist_ok=True)
        (self.sv.state / "watch" / "A-1.json").write_text(
            json.dumps({
                "url": "https://x/A-1",
                "title": "Fix it",
                "mrs": {"portal MR 7": {"state": "open", "url": "https://x/7"}},
            })
        )
        data = self.tickets()
        data["A-1"].update(closed=True, merged=True)
        self.write_tickets(data)
        self.reconcile(5)
        path = self.sv.state / "cleanup" / "A-1.json"
        self.assertEqual(
            json.loads(path.read_text()),
            {
                "key": "A-1",
                "at": 5,
                "reason": "merged and closed",
                "repos": ["portal"],
                "branch": "ai/A-1",
                "url": "https://x/A-1",
                "title": "Fix it",
                "priority": "",
                "rank": UNRANKED,
                "mrs": {"portal MR 7": "https://x/7"},
            },
        )
        self.sv.cleaned("A-1")
        self.assertFalse(path.exists())
        with self.assertRaisesRegex(SystemExit, "A-1 has no cleanup task"):
            self.sv.cleaned("A-1")

    def test_halt_scopes(self):
        self.sv.set_halt(Halt(repos=["portal"]))
        self.assertEqual(self.reconcile(0), [("start", "A-2")])
        self.sv.set_halt(Halt(tickets=["A-2"]))
        self.assertEqual(self.reconcile(1), [("halt", "A-2")])
        self.sv.set_halt(Halt(all=True))
        self.assertEqual(self.reconcile(2), [])
        self.sv.set_halt(Halt(repos=["portal"]))
        self.assertEqual(self.reconcile(3), [("resume", "A-2")])
        self.assertEqual(self.launcher.calls, [("start", "A-2"), ("stop", "A-2"), ("start", "A-2")])

    def test_a_halted_ticket_stays_claimed_and_goes_on_where_it_stopped(self):
        self.reconcile(0)
        update_record(self.sv.state, "A-1", lambda r: r.update(sessions={"work": "S"}, waiting="plan approval"))
        self.reconcile(1)
        before, comments = self.sv.running()["A-1"], self.tickets()["A-1"]["comments"]
        self.sv.set_halt(Halt(all=True))
        for now in (2, 9000, 90000):
            self.reconcile(now)
        self.assertEqual(self.tickets()["A-1"]["comments"], comments)
        self.assertIn(CLAIMED, self.tickets()["A-1"]["labels"])
        self.sv.set_halt(Halt())
        self.assertEqual(self.reconcile(90001), [("resume", "A-1")])
        self.assertEqual(self.sv.running()["A-1"], {**before, "heartbeat": 90001})
        self.assertEqual(self.launcher.calls, [("start", "A-1"), ("stop", "A-1"), ("start", "A-1")])

    def test_a_person_can_still_release_or_finish_a_halted_ticket(self):
        for change, action in (
            (lambda t: t["labels"].remove(CLAIMED), "stop"),
            (lambda t: t.update(closed=True, merged=True), "retire"),
        ):
            with self.subTest(action):
                self.setUp()
                self.reconcile(0)
                self.sv.set_halt(Halt(all=True))
                self.reconcile(1)
                data = self.tickets()
                change(data["A-1"])
                self.write_tickets(data)
                self.assertEqual(self.reconcile(2), [(action, "A-1")])
                self.assertEqual(self.sv.running(), {})

    def test_an_agent_that_does_not_start_again_stays_halted_and_is_retried(self):
        self.reconcile(0)
        self.sv.set_halt(Halt(all=True))
        self.reconcile(1)
        self.sv.set_halt(Halt())
        start, self.launcher.start = self.launcher.start, mock.Mock(side_effect=OSError("no systemd"))
        self.reconcile(2)
        self.assertTrue(self.sv.running()["A-1"]["halted"])
        self.launcher.start = start
        self.assertEqual(self.reconcile(3), [("resume", "A-1")])
        self.assertNotIn("halted", self.sv.running()["A-1"])


class ScopeTest(SupervisorCase):
    def setUp(self):
        super().setUp()
        self.write_tickets({
            "A-1": {"repo": "portal", "labels": [READY], "assignee": "bob"},
            "A-2": {"repo": "portal", "labels": [READY]},
            "A-3": {"repo": "portal", "labels": [READY], "assignee": ME},
            "B-1": {"repo": "portal", "labels": [READY], "assignee": ME},
            "A-4": {"repo": "elsewhere", "labels": [READY], "assignee": ME},
        })

    def starts(self, mode):
        return [a.key for a in self.make(scope(mode), max_tickets=9).plan(now=0) if a.kind == "start"]

    def test_each_mode_picks_its_tickets_inside_projects_and_repos(self):
        self.assertEqual(self.starts("mine"), ["A-3"])
        self.assertEqual(self.starts("mine+unassigned"), ["A-2", "A-3"])
        self.assertEqual(self.starts("any"), ["A-1", "A-2", "A-3"])

    def test_missing_or_bad_scope_starts_nothing_but_halt_still_stops(self):
        for sc in (None, Scope("mine", "", frozenset({"A"}), frozenset({"portal"})), scope("everyone")):
            self.assertEqual([a.kind for a in self.make(sc).plan(now=0)], ["skip"])
        self.reconcile(0, self.make(scope("mine")))
        unscoped = self.make(None)
        unscoped.set_halt(Halt(all=True))
        self.assertEqual(self.reconcile(1, unscoped), [("halt", "A-3"), ("skip", "-")])

    def test_multi_repo_ticket_is_in_scope_only_if_every_repo_is_listed(self):
        self.write_tickets({
            "A-1": {"repos": ["portal", "billing"], "labels": [READY], "assignee": ME},
            "A-2": {"repos": ["portal", "elsewhere"], "labels": [READY], "assignee": ME},
            "A-3": {"repos": [], "labels": [READY], "assignee": ME},
        })
        self.assertEqual(self.starts("mine"), ["A-1", "A-3"])

    def test_halting_one_repo_stops_every_ticket_that_touches_it(self):
        self.write_tickets({
            "A-1": {"repos": ["portal", "billing"], "labels": [READY], "assignee": ME},
            "A-2": {"repos": ["portal"], "labels": [READY], "assignee": ME},
        })
        sv = self.make(scope(), max_tickets=2)
        self.reconcile(0, sv)
        sv.set_halt(Halt(repos=["billing"]))
        self.assertEqual(self.reconcile(1, sv), [("halt", "A-1")])
        self.assertNotIn("halted", sv.running()["A-2"])

    def test_unassigned_ticket_is_assigned_to_me_on_claim(self):
        self.reconcile(0, self.make(scope("mine+unassigned"), max_tickets=1))
        self.assertEqual(self.tickets()["A-2"]["assignee"], ME)

    def test_any_mode_leaves_bob_as_assignee(self):
        self.reconcile(0, self.make(scope("any"), max_tickets=1))
        ticket = self.tickets()["A-1"]
        self.assertEqual(ticket["assignee"], "bob")
        self.assertIn(CLAIMED, ticket["labels"])
        self.assertIn("me's factory agent", ticket["comments"][0]["text"])

    def claim_by(self, who, at):
        data = self.tickets()
        data["A-3"].setdefault("comments", []).append({"at": at, "author": who, "text": f"{CLAIM} {who}'s agent"})
        self.write_tickets(data)

    def test_leaves_a_ticket_alone_while_another_agent_claims_it(self):
        self.claim_by("carol", 1)
        for now in (5, 10, 15):
            self.assertEqual(self.reconcile(now), [("skip", "A-3")])
        self.assertEqual(len(self.tickets()["A-3"]["comments"]), 1)
        self.assertEqual(self.launcher.calls, [])

    def test_backs_off_once_when_another_claim_lands_between_plan_and_apply(self):
        actions = self.sv.plan(now=5)
        self.claim_by("carol", 1)
        self.sv.apply(actions, now=5)
        ticket = self.tickets()["A-3"]
        self.assertNotIn(CLAIMED, ticket["labels"])
        self.assertIn("carol got there first", ticket["comments"][-1]["text"])
        self.assertEqual(self.launcher.calls, [])

    def test_a_claim_that_never_got_its_label_expires(self):
        self.claim_by("carol", 1)
        self.assertEqual(self.reconcile(4000), [("start", "A-3")])
        self.assertIn(CLAIMED, self.tickets()["A-3"]["labels"])

    def test_exactly_one_of_two_racing_agents_keeps_an_unassigned_ticket(self):
        self.write_tickets({"A-3": {"repo": "portal", "labels": [READY]}})
        rivals = []
        for who in ("ann", "bob"):
            sc = Scope("mine+unassigned", who, frozenset({"A"}), frozenset({"portal"}))
            tracker = FileTracker(self.tracker_path, who)
            rivals.append(Supervisor(tracker, RecordingLauncher(), self.dir / who, scope=sc))
        plans = [sv.plan() for sv in rivals]
        for sv, actions in zip(rivals, plans, strict=True):
            sv.apply(actions)
        self.assertEqual([list(sv.running()) for sv in rivals], [["A-3"], []])
        self.assertEqual(self.tickets()["A-3"]["assignee"], "ann")
        before = len(self.tickets()["A-3"]["comments"])
        for sv in rivals:
            sv.reconcile()
        self.assertEqual(len(self.tickets()["A-3"]["comments"]), before)

    def test_one_person_s_factories_on_two_computers_never_share_a_ticket(self):
        self.write_tickets({"A-3": {"repo": "portal", "labels": [READY]}})
        sc = Scope("mine+unassigned", ME, frozenset({"A"}), frozenset({"portal"}))
        tracker = FileTracker(self.tracker_path, ME)
        first, second = (
            Supervisor(tracker, RecordingLauncher(), self.dir / name, scope=sc) for name in ("laptop", "studio")
        )
        actions = second.plan()
        with mock.patch.object(tracker, "add_label"):
            first.apply(first.plan())
        self.assertEqual([(a.kind, a.key) for a in second.plan()], [("skip", "A-3")])
        second.apply(actions)
        self.assertEqual((list(first.running()), list(second.running())), (["A-3"], []))
        self.assertIn(
            f"{ME}'s factory on another computer got there first", self.tickets()["A-3"]["comments"][-1]["text"]
        )

    def test_a_factory_goes_on_with_its_own_claim_that_got_no_label(self):
        text = claim_text(ME, factory_id(self.sv.state))
        for said in (text, f"{CLAIM} {ME}'s factory agent is taking this ticket."):
            with self.subTest(said):
                data = self.tickets()
                data["A-3"]["comments"] = [{"at": 1, "author": ME, "text": said}]
                self.write_tickets(data)
                self.assertIn(("start", "A-3"), [(a.kind, a.key) for a in self.sv.plan(now=5)])

    def test_a_released_claim_can_be_taken_again(self):
        data = self.tickets()
        data["A-3"]["comments"] = [
            {"at": 1, "author": "carol", "text": f"{CLAIM} carol's factory agent"},
            {"at": 2, "author": "carol", "text": f"{RELEASED} lease expired."},
        ]
        self.write_tickets(data)
        self.reconcile(5)
        self.assertIn(CLAIMED, self.tickets()["A-3"]["labels"])


class OldNewsTest(SupervisorCase):
    """What a pass knew before it may not be true any more."""

    def setUp(self):
        super().setUp()
        self.reconcile(0)

    def comments(self):
        return [c["text"] for c in self.tracker.comments("A-1")]

    def test_a_ticket_that_cannot_be_read_is_not_asked_to_be_closed(self):
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="MR review", mrs="merged"))
        said = self.comments()
        with mock.patch.object(self.tracker, "get", side_effect=ServiceError("GitHub did not answer")):
            for now in (1, 2):
                self.reconcile(now)
        self.assertEqual(self.comments(), said)
        self.assertTrue(read_record(self.sv.state, "A-1")["unread"])
        self.sv.poll(now=3)
        self.assertNotIn("unread", read_record(self.sv.state, "A-1"))

    def test_a_poll_that_fails_marks_the_ticket_unread_and_keeps_what_was_asked(self):
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="MR review", mrs="merged", asked="merged"))
        said = self.comments()
        with mock.patch.object(self.tracker, "mrs", side_effect=ServiceError("GitHub did not answer")):
            self.sv.poll(now=1)
        self.assertTrue(read_record(self.sv.state, "A-1")["unread"])
        self.reconcile(2)
        self.assertEqual(self.comments(), said)
        self.assertEqual(read_record(self.sv.state, "A-1")["asked"], "merged")

    def ask_after(self, meanwhile):
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="which column?", last_wake=time.time() - 60))
        actions = self.sv.plan(now=1)
        self.assertIn("flag", [a.kind for a in actions])
        meanwhile()
        self.sv.apply(actions, now=1)
        return [text for text in self.comments() if "which column?" in text]

    def test_a_question_is_asked(self):
        self.assertEqual(len(self.ask_after(lambda: None)), 1)

    def test_a_question_answered_during_the_pass_is_not_asked(self):
        def answer():
            inbox.enqueue(self.sv.state, "A-1", "user", "the date", from_person=True)

        self.assertEqual(self.ask_after(answer), [])
        self.assertNotIn("asked", read_record(self.sv.state, "A-1"))

    def test_a_message_that_came_while_the_asking_run_was_going_stops_the_question(self):
        with mock.patch("factory.inbox.time.time", return_value=time.time() - 120):
            inbox.enqueue(self.sv.state, "A-1", "user", "the date", from_person=True)
        self.assertEqual(self.ask_after(lambda: None), [])

    def test_a_question_that_a_run_dealt_with_during_the_pass_is_not_asked(self):
        def ran():
            update_record(self.sv.state, "A-1", lambda r: r.pop("waiting"))

        self.assertEqual(self.ask_after(ran), [])


class FaultTest(SupervisorCase):
    def running_two(self):
        sv = self.make(scope(), max_tickets=5)
        self.reconcile(0, sv)
        self.assertEqual(sv.running().keys(), {"A-1", "A-2"})
        return sv

    def stops(self):
        return [key for kind, key in self.launcher.calls if kind == "stop"]

    def test_halting_and_resuming_work_while_the_tracker_is_down(self):
        sv = self.running_two()
        self.tracker_path.write_text("{ broken")
        sv.set_halt(Halt(all=True))
        sv.follow_halt()
        self.assertEqual(self.stops(), ["A-1", "A-2"])
        sv.set_halt(Halt())
        sv.follow_halt()
        self.assertEqual(self.launcher.calls[-2:], [("start", "A-1"), ("start", "A-2")])
        self.assertEqual(sv.errors, [])

    def test_an_unreadable_halt_flag_halts_everything(self):
        self.running_two()
        (self.sv.control / "halt.json").write_text("{ half a fi")
        self.assertTrue(self.sv.halt().all)

    def test_a_deleted_ticket_is_stopped_and_does_not_block_the_others(self):
        sv = self.running_two()
        data = self.tickets()
        del data["A-1"]
        data["A-2"].update(closed=True, merged=True)
        self.write_tickets(data)
        self.assertEqual(self.reconcile(1, sv), [("stop", "A-1"), ("retire", "A-2")])
        self.assertEqual(sv.running(), {})
        self.assertEqual(sv.errors, [])

    def damage(self, folder, key="A-1", text="{ half a fi"):
        path = self.sv.state / folder / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_a_damaged_record_is_reported_and_does_not_block_the_others(self):
        for text in ("{ half a fi", "[]"):
            with self.subTest(text):
                self.setUp()
                sv = self.running_two()
                self.damage("sessions", text=text)
                data = self.tickets()
                data["A-2"].update(closed=True, merged=True)
                self.write_tickets(data)
                self.assertEqual(self.reconcile(1, sv), [("retire", "A-2")])
                self.assertIn(CLAIMED, self.tickets()["A-1"]["labels"])
                [error] = sv.errors
                self.assertIn("sessions/A-1.json is damaged", error)

    def test_a_damaged_record_still_holds_its_slot(self):
        self.assertEqual(self.reconcile(0), [("start", "A-1")])
        self.damage("sessions")
        self.assertEqual(self.reconcile(1), [])

    def test_any_halt_that_could_be_meant_for_it_stops_a_damaged_ticket(self):
        for halt, stopped in (
            (Halt(all=True), ["A-1", "A-2"]),
            (Halt(tickets=["A-1"]), ["A-1"]),
            (Halt(repos=["billing"]), ["A-1", "A-2"]),
            (Halt(tickets=["A-2"]), ["A-2"]),
        ):
            with self.subTest(halt=halt):
                self.setUp()
                sv = self.running_two()
                self.damage("sessions")
                sv.set_halt(halt)
                sv.follow_halt()
                self.assertEqual(self.stops(), stopped)

    def test_a_damaged_inbox_or_watch_file_does_not_block_the_others(self):
        for folder in ("inbox/A-1", "watch"):
            with self.subTest(folder):
                self.setUp()
                sv = self.running_two()
                update_record(sv.state, "A-1", lambda r: r.update(waiting="MR review", mrs="open", ci="passed"))
                self.damage(folder)
                data = self.tickets()
                data["A-2"]["comments"].append({"at": 5, "author": "ann", "text": "look at this"})
                self.write_tickets(data)
                sv.plan(now=1)
                sv.poll(now=1)
                self.assertEqual(len(sv.errors), 1, sv.errors)
                self.assertIn("look at this", [e["text"] for _, e in inbox.pending(sv.state, "A-2")])

    def test_a_halt_set_after_planning_starts_nothing(self):
        actions = self.sv.plan(now=0)
        self.sv.set_halt(Halt(all=True))
        self.sv.apply(actions, now=0)
        self.assertEqual(self.launcher.calls, [])

    def test_a_halt_set_during_the_start_stops_that_agent(self):
        self.launcher.start = lambda key: self.sv.set_halt(Halt(all=True))
        self.reconcile(0)
        self.assertEqual(self.stops(), ["A-1"])
        self.assertTrue(self.sv.running()["A-1"]["halted"])
        self.assertIn(CLAIMED, self.tickets()["A-1"]["labels"])

    def test_my_own_released_ticket_can_be_picked_up_again_even_with_a_branch(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["ai_branch"] = True
        self.write_tickets(data)
        self.sv.apply([Action("stop", "A-1", "released")], now=1)
        self.assertEqual(self.reconcile(2), [("start", "A-1")])

    def test_one_whose_claim_a_person_took_off_is_left_for_a_person_to_claim(self):
        self.reconcile(0)
        self.tracker.remove_label("A-1", CLAIMED)
        self.assertIn(("stop", "A-1"), self.reconcile(1))
        self.assertNotIn(("start", "A-1"), self.reconcile(2))
        self.assertNotIn(CLAIMED, self.tickets()["A-1"]["labels"])

    def test_closed_without_a_merge_frees_the_slot_unless_an_mr_is_open(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"].update(closed=True, open_mr=True)
        self.write_tickets(data)
        self.assertEqual(self.reconcile(1), [])
        data["A-1"]["open_mr"] = False
        self.write_tickets(data)
        self.assertEqual(self.reconcile(2), [("retire", "A-1"), ("start", "A-2")])

    def test_waiting_is_asked_once_and_cleared_when_answered(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["mrs"] = [{"repo": "portal", "number": 1, "sha": "a"}]
        self.write_tickets(data)
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="go-ahead to publish"))
        self.assertEqual(self.reconcile(1), [("flag", "A-1")])
        self.assertEqual(self.reconcile(2), [])
        ticket = self.tickets()["A-1"]
        self.assertEqual((ticket["mrs"][0]["labels"], ATTENTION in ticket["labels"]), ([ATTENTION], False))
        self.assertIn("Waiting on: go-ahead to publish", ticket["comments"][-1]["text"])
        update_record(self.sv.state, "A-1", lambda r: r.pop("waiting"))
        self.assertEqual(self.reconcile(3), [("clear", "A-1")])
        self.assertEqual(self.tickets()["A-1"]["mrs"][0]["labels"], [])

    def test_ready_to_merge_is_posted_once_though_ci_runs_again(self):
        self.reconcile(0)
        inbox.drop(self.sv.state, "A-1")
        for now, result, kind in ((1, "passed", "flag"), (2, "running", "clear"), (3, "passed", "flag")):
            update_record(self.sv.state, "A-1", lambda r, was=result: r.update(waiting="MR review", mrs="open", ci=was))
            self.assertEqual(self.reconcile(now), [(kind, "A-1")])
        ticket = self.tickets()["A-1"]
        self.assertEqual(sum("Ready for a person" in c["text"] for c in ticket["comments"]), 1)
        self.assertNotIn(PASSED, ticket["labels"])

    def test_a_label_the_code_tool_refuses_does_not_keep_the_question_from_the_ticket(self):
        self.reconcile(0)
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="go-ahead to publish"))
        with mock.patch.object(self.sv.tracker, "mark", side_effect=ServiceError("GitHub refused the token")):
            self.assertEqual(self.reconcile(1), [("flag", "A-1")])
        self.assertIn("Waiting on: go-ahead", self.tickets()["A-1"]["comments"][-1]["text"])
        self.assertEqual(self.reconcile(2), [])

    def test_only_one_reconcile_applies_at_a_time(self):
        self.sv.state.mkdir(parents=True, exist_ok=True)
        with open(self.sv.state / "reconcile.lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual([a.kind for a in self.sv.reconcile()], ["skip"])
        self.assertEqual(self.launcher.calls, [])


class WatchTest(SupervisorCase):
    def setUp(self):
        super().setUp()
        self.sv = Supervisor(
            self.tracker,
            self.launcher,
            self.dir / "state",
            max_tickets=1,
            lease_minutes=1e6,
            scope=scope(),
            poll_minutes=10,
            conflict_minutes=60,
        )
        self.reconcile(0)
        self.now, self.looks = 0, []
        real = self.tracker.ci
        self.tracker.ci = lambda mr: self.looks.append(self.now) or real(mr)

    def mr(self, sha="a", status=None, started=0, finished=None, detail="", queued=False, **fields):
        data = self.tickets()
        run = {
            "id": f"{sha}{finished}",
            "status": status,
            "started": started,
            "finished": finished,
            "detail": detail,
            "queued": queued,
        }
        data["A-1"]["mrs"] = [{"repo": "portal", "number": 1, "sha": sha, "ci": run if status else None, **fields}]
        self.write_tickets(data)

    def poll_until(self, end, start=0):
        for self.now in range(start, end, 300):
            self.sv.poll(now=self.now)

    def news(self):
        return [e for _, e in inbox.pending(self.sv.state, "A-1")][1:]

    def reviewer_flags(self, approved):
        self.sv.scope = replace(self.sv.scope, reviewers=frozenset(approved))
        said = [
            {"at": at, "kind": "comment", "author": author, "text": "Rename it.", "reviewer": pushes}
            for at, (author, pushes) in enumerate((("Bob", True), ("eve", True), ("carol", False)), 1)
        ]
        self.mr()
        self.tracker.changes = lambda key, since: said
        self.sv.poll(now=600)
        return {e["author"]: e.get("reviewer", False) for e in self.news() if e["kind"] == "comment"}

    def test_with_approved_reviewers_only_they_can_ask_for_changes(self):
        self.assertEqual(self.reviewer_flags({"bob", "carol"}), {"Bob": True, "eve": False, "carol": False})

    def test_without_approved_reviewers_anyone_who_can_push_can_ask(self):
        self.assertEqual(self.reviewer_flags(()), {"Bob": True, "eve": True, "carol": False})

    def test_running_ci_is_left_alone_until_it_should_be_done(self):
        for _ in range(3):
            ci.learn(self.sv.state, "portal", 3000)
        self.mr(status="running")
        self.poll_until(3300)
        self.assertEqual(self.looks, [0])
        self.mr(status="passed", finished=3100)
        self.poll_until(20000, start=3300)
        self.assertEqual(self.looks[:2], [0, 3600])
        self.assertEqual(ci.durations(self.sv.state, "portal"), [3000, 3000, 3000, 3100])
        self.assertEqual(self.news(), [])
        self.assertEqual(self.sv.running()["A-1"]["ci"], "passed")

    def test_a_pass_that_comes_a_little_early_still_polls(self):
        sv = Supervisor(self.tracker, self.launcher, self.sv.state, scope=scope(), poll_minutes=5, conflict_minutes=5)
        polls = []
        real = self.tracker.mrs
        self.tracker.mrs = lambda ticket: polls.append(now) or real(ticket)
        passes = (0, 60, 290, 595, 880)
        for now in passes:
            sv.poll(now=now)
        self.assertEqual(polls, [0, 290, 595, 880])

    def test_queued_ci_is_looked_at_on_every_poll_until_it_starts(self):
        def watched():
            return json.loads((self.sv.state / "watch" / "A-1.json").read_text())["mrs"]["portal MR 1"]["queued"]

        for _ in range(3):
            ci.learn(self.sv.state, "portal", 3000)
        self.mr(status="running", queued=True)
        self.poll_until(1500)
        self.assertGreater(len(self.looks), 1)
        self.assertTrue(watched())
        self.mr(status="running")
        self.poll_until(2700, start=1500)
        self.assertFalse(watched())
        seen = len(self.looks)
        self.poll_until(3000, start=2700)
        self.assertEqual(len(self.looks), seen)

    def test_running_cis_jobs_are_asked_for_on_every_look_and_dropped_when_it_ends(self):
        def shown():
            return json.loads((self.sv.state / "watch" / "A-1.json").read_text())["mrs"]["portal MR 1"].get("progress")

        def step(at):
            return [{"job": "test", "at": at, "of": 9, "step": "Run tests"}]

        for _ in range(3):
            ci.learn(self.sv.state, "portal", 3000)
        self.mr(status="running", progress=step(4))
        self.poll_until(600)
        self.assertEqual(shown(), step(4))
        self.mr(status="running", progress=step(5))
        self.poll_until(900, start=600)
        self.assertEqual((shown(), self.looks), (step(5), [0]))
        real = self.tracker.progress
        self.tracker.progress = mock.Mock(side_effect=ServiceError("GitLab did not answer"))
        self.poll_until(1500, start=900)
        self.assertIsNone(shown())
        self.assertEqual(self.sv.running()["A-1"]["ci"], "running")
        self.tracker.progress = real
        self.poll_until(2100, start=1500)
        self.assertEqual(shown(), step(5))
        with mock.patch.object(self.tracker, "mrs", side_effect=ServiceError("GitLab did not answer")):
            self.poll_until(2700, start=2100)
        self.assertIsNone(shown())
        self.mr(status="passed", finished=3100, progress=step(9))
        self.poll_until(4500, start=2700)
        self.assertIsNone(shown())

    def test_a_branch_without_an_mr_is_kept_until_it_gets_one(self):
        def watched():
            watch = json.loads((self.sv.state / "watch" / "A-1.json").read_text())
            return list(watch["mrs"]), watch["branches"]

        data = self.tickets()
        data["A-1"]["branches"] = [
            {"repo": repo, "name": "ai/A-1", "url": f"https://x/{repo}"} for repo in ("portal", "acme")
        ]
        data["A-1"]["mrs"] = [{"repo": "portal", "number": 1, "sha": "a"}]
        self.write_tickets(data)
        self.poll_until(300)
        self.assertEqual(watched(), (["portal MR 1"], {"acme ai/A-1": "https://x/acme"}))
        data["A-1"]["mrs"].append({"repo": "acme", "number": 4, "sha": "b"})
        self.write_tickets(data)
        self.poll_until(900, start=600)
        self.assertEqual(watched(), (["portal MR 1", "acme MR 4"], {}))

    def test_a_conflict_on_a_branch_without_an_mr_wakes_the_agent_once(self):
        def conflict(there):
            data = self.tickets()
            data["A-1"]["branches"] = [{"repo": "portal", "name": "ai/A-1", "conflict": there}]
            self.write_tickets(data)

        def told():
            return [e["text"] for _, e in inbox.pending(self.sv.state, "A-1") if e["kind"] == "conflict"]

        conflict(False)
        self.poll_until(300)
        self.assertEqual((told(), self.sv.running()["A-1"]["conflict"]), ([], False))
        conflict(True)
        self.poll_until(7000, start=3600)
        self.assertEqual(len(told()), 1)
        self.assertIn("portal ai/A-1, which has no MR yet, conflicts", told()[0])
        self.assertTrue(self.sv.running()["A-1"]["conflict"])
        conflict(False)
        self.poll_until(11000, start=7200)
        self.assertEqual((len(told()), self.sv.running()["A-1"]["conflict"]), (1, False))

    def test_unknown_ci_is_looked_at_less_and_less_often(self):
        self.mr(status="running")
        self.poll_until(6 * 3600)
        gaps = [b - a for a, b in zip(self.looks, self.looks[1:], strict=False)]
        self.assertLess(len(self.looks), 10)
        self.assertEqual(gaps, sorted(gaps))

    def test_a_run_counts_as_stuck_only_after_four_hours(self):
        ci.learn(self.sv.state, "portal", 1800)
        self.mr(status="running")
        self.poll_until(4 * 3600)
        self.assertEqual(self.sv.running()["A-1"]["ci"], "running")
        self.poll_until(5 * 3600, start=4 * 3600)
        self.assertEqual(self.sv.running()["A-1"]["ci"], "stuck")

    def test_a_failure_wakes_once_and_a_rerun_that_passes_is_noticed(self):
        self.mr(status="failed", finished=60, detail="lint")
        self.poll_until(7200)
        self.assertEqual([(e["kind"], e["mr"]) for e in self.news()], [("pipeline", "portal MR 1")])
        self.mr(status="passed", finished=7300)
        self.poll_until(14400, start=7200)
        self.assertEqual(self.sv.running()["A-1"]["ci"], "passed")
        self.assertEqual(len(self.news()), 1)

    def test_a_rerun_that_fails_after_a_pass_on_the_same_commit_is_noticed(self):
        self.mr(status="passed", finished=60)
        self.poll_until(1200)
        self.mr(status="failed", finished=1300, detail="flaky")
        self.poll_until(2400, start=1200)
        self.assertEqual(self.sv.running()["A-1"]["ci"], "failed")
        self.assertEqual([e["kind"] for e in self.news()], ["pipeline"])

    def move_main(self, sha):
        data = json.loads(self.tracker.path.read_text())
        self.tracker.path.write_text(json.dumps({**data, "heads": {"portal": sha}}))

    def test_a_merge_by_anybody_has_the_repos_tickets_checked_for_conflicts_at_once(self):
        self.mr(status="passed", finished=60)
        self.move_main("m1")
        self.sv.poll(now=0)
        self.mr(status="passed", finished=60, conflict=True)
        self.move_main("m1")
        self.sv.poll(now=60)
        self.assertEqual(self.news(), [])
        self.move_main("m2")
        self.sv.poll(now=61)
        self.assertEqual([e["kind"] for e in self.news()], ["conflict"])
        self.assertTrue(self.sv.running()["A-1"]["conflict"])

    def test_a_conflict_the_code_host_is_still_working_out_is_asked_about_every_pass(self):
        self.mr(status="passed", finished=60)
        answers = [None, None, True]
        self.tracker.conflict = lambda mr: answers.pop(0)
        for now in (0, 60, 120, 180):
            self.sv.poll(now=now)
        self.assertEqual(answers, [])
        self.assertEqual([e["kind"] for e in self.news()], ["conflict"])

    def test_the_log_says_once_when_ci_starts_and_ends(self):
        self.sv.poll(now=0)
        self.mr(status="running")
        for now in (600, 1200):
            self.sv.poll(now=now)
        self.mr(status="passed", finished=60)
        self.sv.poll(now=5000)
        logged = [(e["running"], e["whole"]) for e in read_events(self.sv.state, 0) if e["kind"] == "ci"]
        self.assertEqual(logged, [(False, True), (True, False), (False, False)])

    def test_a_ticket_is_looked_at_again_right_after_its_agents_run(self):
        self.mr(status="passed", finished=60)
        self.sv.poll(now=0)
        update_record(self.sv.state, "A-1", lambda r: r.update(ci="unknown", last_wake=50))
        self.sv.poll(now=60)
        self.assertEqual(self.sv.running()["A-1"]["ci"], "passed")

    def test_a_repo_whose_newest_commit_cant_be_read_is_reported_and_its_tickets_still_polled(self):
        def refuse(repo):
            raise ServiceError("GitHub did not answer")

        self.tracker.head = refuse
        self.mr(status="failed", finished=60)
        self.sv.poll(now=0)
        self.assertIn("portal's newest commit", self.sv.errors[0])
        self.assertEqual([e["kind"] for e in self.news()], ["pipeline"])

    def test_a_conflict_wakes_once_per_commit(self):
        self.mr(status="passed", finished=60, conflict=True)
        self.poll_until(4 * 3600)
        self.assertEqual([e["kind"] for e in self.news()], ["conflict"])
        self.mr(sha="b", status="passed", finished=60, conflict=True)
        self.poll_until(5 * 3600, start=4 * 3600)
        self.assertEqual([e["kind"] for e in self.news()], ["conflict", "conflict"])

    def two_mrs(self, first, second, **ticket):
        """A-1 and A-2 with an MR each in the same repo."""
        data = self.tickets()
        run = {"id": "r", "status": "passed", "started": 0, "finished": 60, "detail": "", "queued": False}
        for number, (key, fields) in enumerate((("A-1", first), ("A-2", second)), 1):
            data[key] = {
                **data["A-1"],
                **data.get(key, {}),
                "mrs": [{"repo": "portal", "number": number, "sha": "a", "ci": run, **fields}],
            }
        data["A-2"].update(ticket)
        self.write_tickets(data)
        if not read_record(self.sv.state, "A-2"):
            write_record(self.sv.state, "A-2", {**read_record(self.sv.state, "A-1"), "key": "A-2", "started": 5})

    def conflicts_told(self):
        return {
            key: sum(e["kind"] == "conflict" for _, e in inbox.pending(self.sv.state, key)) for key in ("A-1", "A-2")
        }

    def test_only_the_mr_that_is_next_to_merge_has_its_conflict_resolved(self):
        self.two_mrs({"conflict": True}, {"conflict": True})
        for now in (0, 3600):
            self.sv.poll(now=now)
        self.assertEqual(self.conflicts_told(), {"A-1": 1, "A-2": 0})
        self.assertEqual(read_watch(self.sv.state, "A-2")["mrs"]["portal MR 2"]["behind"], "portal MR 1")
        self.two_mrs({"sha": "b"}, {"conflict": True})
        self.sv.poll(now=7200)
        self.assertEqual(self.conflicts_told()["A-2"], 0)
        self.two_mrs({"sha": "b", "state": "merged"}, {"conflict": True})
        self.sv.poll(now=10800)
        self.assertEqual(self.conflicts_told()["A-2"], 1)
        self.assertEqual(read_watch(self.sv.state, "A-2")["mrs"]["portal MR 2"]["behind"], "")

    def test_a_ticket_of_higher_priority_has_its_conflict_resolved_first(self):
        self.two_mrs({"conflict": True}, {"conflict": True}, priority="High")
        self.sv.poll(now=0)
        self.assertEqual(self.conflicts_told(), {"A-1": 0, "A-2": 1})

    def test_a_conflict_does_not_wait_for_an_mr_that_is_stuck_or_after_a_persons_message(self):
        failed = {"id": "f", "status": "failed", "started": 0, "finished": 60, "detail": "", "queued": False}
        for why, first, record in (
            ("CI failed", {"ci": failed}, {}),
            ("asks a person", {}, {"waiting": "which design"}),
            ("runs fail", {}, {"failures": 2}),
            ("a person drives", {}, {"driver": "person"}),
            ("a message", {}, None),
        ):
            with self.subTest(why):
                for key in ("A-1", "A-2"):
                    inbox.ack([path for path, _ in inbox.pending(self.sv.state, key)])
                write_watch(self.sv.state, "A-2", {})
                self.two_mrs(first, {"conflict": True})
                before = read_record(self.sv.state, "A-1")
                if record is None:
                    inbox.enqueue(self.sv.state, "A-2", "user", "Resolve it now.", from_person=True)
                else:
                    update_record(self.sv.state, "A-1", lambda r, more=record: r.update(more))
                self.sv.poll(now=0)
                self.assertEqual(self.conflicts_told()["A-2"], 1)
                write_record(self.sv.state, "A-1", before)
                write_watch(self.sv.state, "A-1", {})

    def test_an_edited_ticket_wakes_once_and_ignored_authors_never(self):
        self.sv.scope = Scope("mine", ME, frozenset({"A"}), frozenset({"portal"}), ignore=frozenset({"lintbot"}))
        self.poll_until(300)
        data = self.tickets()
        data["A-1"].update(
            text="new criteria",
            comments=[
                {"at": 5, "author": "lintbot", "text": "42 warnings"},
                {"at": 6, "author": ME, "text": "[factory review] Rename this."},
                {"at": 10**10, "author": "coverage", "text": "80%", "bot": "GitLab"},
            ],
        )
        self.write_tickets(data)
        self.poll_until(3600, start=600)
        self.assertEqual([e["kind"] for e in self.news()], ["ticket"])
        self.assertEqual(found.bots(self.sv.state), {"coverage": "GitLab"})

    def tell(self, **facts):
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="MR review", **facts))
        return [(a.kind, a.topic) for a in self.sv.plan(now=1) if a.key == "A-1"]

    def test_what_people_are_told_while_the_mr_is_theirs(self):
        cases = [
            ({"mrs": "open", "ci": "running"}, []),
            ({"mrs": "open", "ci": "passed"}, [("flag", "ready")]),
            ({"mrs": "open", "ci": "passed", "conflict": True}, []),
            ({"mrs": "open", "ci": "failed"}, []),
            ({"mrs": "open", "ci": "stuck"}, [("flag", "ci-stuck")]),
            ({"mrs": "merged"}, [("flag", "merged")]),
            ({"mrs": "closed"}, [("flag", "closed")]),
            ({"mrs": "merged", "ci": "unknown"}, []),
            ({"mrs": "closed", "ci": "unknown"}, []),
        ]
        inbox.drop(self.sv.state, "A-1")
        for facts, told in cases:
            with self.subTest(facts=facts):
                self.assertEqual(self.tell(**{"conflict": False, **facts}), told)

    def test_merged_is_not_posted_again_after_a_run_that_changes_nothing(self):
        inbox.drop(self.sv.state, "A-1")
        self.assertEqual(self.tell(mrs="merged", ci=None, asked="merged"), [])
        self.assertEqual(self.tell(ci="unknown"), [])
        self.assertEqual(self.tell(ci=None), [])

    def test_a_merged_part_wakes_the_agent_only_while_others_are_open(self):
        def state(first, second):
            data = self.tickets()
            data["A-1"]["mrs"] = [
                {"repo": "portal", "number": n, "sha": str(n), "state": s} for n, s in ((1, first), (2, second))
            ]
            self.write_tickets(data)

        state("open", "open")
        self.poll_until(300)
        state("merged", "open")
        self.poll_until(900, start=600)
        self.assertEqual([e["kind"] for e in self.news()], ["merged"])
        state("merged", "merged")
        self.poll_until(1500, start=1200)
        self.assertEqual(len(self.news()), 1)
        self.assertEqual(self.sv.running()["A-1"]["mrs"], "merged")


class PollTest(SupervisorCase):
    def test_an_event_that_arrives_late_is_still_delivered_once(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["comments"] = [{"at": 500, "author": "bob", "text": "second"}]
        self.write_tickets(data)
        self.sv.poll()
        data["A-1"]["comments"].insert(0, {"at": 400, "author": "bob", "text": "first, but slow to arrive"})
        self.write_tickets(data)
        self.sv.poll()
        self.sv.poll()
        texts = [e["text"] for _, e in inbox.pending(self.sv.state, "A-1")]
        self.assertEqual(sorted(texts[1:]), ["first, but slow to arrive", "second"])

    def test_delivers_changes_once_including_mine_but_not_the_agents(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["comments"].append({"at": 5, "author": "bob", "text": "Can you also cover empty input?"})
        data["A-1"]["comments"].append({"at": 6, "author": ME, "text": "[factory] state: build pass"})
        data["A-1"]["comments"].append({"at": 7, "author": ME, "text": "Use the v2 endpoint instead."})
        data["A-1"]["events"] = [{"at": 8, "kind": "pipeline", "author": "gitlab", "text": "MR pipeline failed"}]
        self.write_tickets(data)
        self.assertEqual([(a.kind, a.key) for a in self.sv.poll()], [("deliver", "A-1")])
        texts = [e["text"] for _, e in inbox.pending(self.sv.state, "A-1")]
        self.assertEqual(
            texts[1:], ["Can you also cover empty input?", "Use the v2 endpoint instead.", "MR pipeline failed"]
        )
        self.assertEqual(self.sv.poll(), [])
        self.assertEqual(len(inbox.pending(self.sv.state, "A-1")), 4)

    def test_dry_poll_reports_without_delivering(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["comments"].append({"at": 5, "author": "bob", "text": "ping"})
        self.write_tickets(data)
        self.assertEqual(len(self.sv.poll(apply=False)), 1)
        self.assertEqual(len(self.sv.poll(apply=False)), 1)
        self.assertEqual(len(inbox.pending(self.sv.state, "A-1")), 1)


class CliTest(unittest.TestCase):
    def test_halt_persists_and_stops_running_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "tracker.json").write_text(
                json.dumps({"tickets": {"A-1": {"repo": "portal", "assignee": ME, "labels": [READY]}}})
            )
            log = d / "calls.log"
            cfg = d / "factory.toml"
            cfg.write_text(
                f'[supervisor]\nstate_dir = "{d / "state"}"\nclaim = "auto"\n'
                f'[scope]\nmode = "mine"\nuser = "{ME}"\nprojects = ["A"]\nrepos = ["portal"]\n'
                f'[tickets]\nkind = "file"\npath = "{d / "tracker.json"}"\n'
                f'[launcher]\nstart = ["sh", "-c", "echo start {{key}} >> {log}"]\n'
                f'stop = ["sh", "-c", "echo stop {{key}} >> {log}"]\n'
            )
            out = io.StringIO()
            with redirect_stdout(out):
                supervisor.main(["--config", str(cfg), "reconcile"])
                self.assertFalse(log.exists())
                supervisor.main(["--config", str(cfg), "reconcile", "--apply"])
                supervisor.main(["--config", str(cfg), "halt"])
                supervisor.main(["--config", str(cfg), "reconcile", "--apply"])
            self.assertIn("dry run", out.getvalue())
            self.assertIn("scope: mine", out.getvalue())
            self.assertEqual(log.read_text().split("\n")[:2], ["start A-1", "stop A-1"])
            self.assertTrue(json.loads((d / "state" / "halt.json").read_text())["all"])


if __name__ == "__main__":
    unittest.main()
