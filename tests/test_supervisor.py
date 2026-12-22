import fcntl
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from factory import inbox, supervisor
from factory.store import update_record
from factory.supervisor import ATTENTION, CLAIM, RELEASED, Halt, Supervisor
from factory.tracker import CLAIMED, READY, FileTracker, Scope, make_tracker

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
        return Supervisor(self.tracker, self.launcher, self.dir / "state",
                          max_tickets=max_tickets, lease_minutes=60, scope=sc)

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

    def test_skips_claimed_labelled_and_already_branched_tickets(self):
        self.write_tickets({
            "A-1": {"repo": "portal", "assignee": ME, "labels": [READY, CLAIMED]},
            "A-2": {"repo": "portal", "assignee": ME, "labels": [READY, "ai-task::failed"]},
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

    def test_restarts_that_never_come_back_flag_the_ticket_once_and_keep_it(self):
        self.reconcile(0)
        kinds = [self.reconcile(t)[0][0] for t in (4000, 8000, 12000, 16000)]
        self.assertEqual(kinds, ["restart", "restart", "restart", "flag"])
        self.assertEqual(self.reconcile(20000), [])
        ticket = self.tickets()["A-1"]
        self.assertIn(CLAIMED, ticket["labels"])
        self.assertIn(ATTENTION, ticket["labels"])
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

    def test_halt_scopes(self):
        self.sv.set_halt(Halt(repos=["portal"]))
        self.assertEqual(self.reconcile(0), [("start", "A-2")])
        self.sv.set_halt(Halt(tickets=["A-2"]))
        self.assertEqual(self.reconcile(1), [("stop", "A-2"), ("start", "A-1")])
        self.sv.set_halt(Halt(all=True))
        self.assertEqual(self.reconcile(2), [("stop", "A-1")])
        self.assertEqual(self.reconcile(3), [])
        self.assertEqual(self.sv.running(), {})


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
        self.assertEqual(self.reconcile(1, unscoped), [("stop", "A-3"), ("skip", "-")])

    def test_multi_repo_ticket_is_in_scope_only_if_every_repo_is_listed(self):
        self.write_tickets({
            "A-1": {"repos": ["portal", "billing"], "labels": [READY], "assignee": ME},
            "A-2": {"repos": ["portal", "elsewhere"], "labels": [READY], "assignee": ME},
            "A-3": {"repos": [], "labels": [READY], "assignee": ME},
        })
        self.assertEqual(self.starts("mine"), ["A-1"])

    def test_halting_one_repo_stops_every_ticket_that_touches_it(self):
        self.write_tickets({
            "A-1": {"repos": ["portal", "billing"], "labels": [READY], "assignee": ME},
            "A-2": {"repos": ["portal"], "labels": [READY], "assignee": ME},
        })
        sv = self.make(scope(), max_tickets=2)
        self.reconcile(0, sv)
        sv.set_halt(Halt(repos=["billing"]))
        self.assertEqual(self.reconcile(1, sv), [("stop", "A-1")])
        self.assertEqual(sv.running().keys(), {"A-2"})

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

    def test_a_released_claim_can_be_taken_again(self):
        data = self.tickets()
        data["A-3"]["comments"] = [
            {"at": 1, "author": "carol", "text": f"{CLAIM} carol's factory agent"},
            {"at": 2, "author": "carol", "text": f"{RELEASED} lease expired."},
        ]
        self.write_tickets(data)
        self.reconcile(5)
        self.assertIn(CLAIMED, self.tickets()["A-3"]["labels"])


class FaultTest(SupervisorCase):
    def running_two(self):
        sv = self.make(scope(), max_tickets=5)
        self.reconcile(0, sv)
        self.assertEqual(sv.running().keys(), {"A-1", "A-2"})
        return sv

    def stops(self):
        return [key for kind, key in self.launcher.calls if kind == "stop"]

    def test_halt_stops_agents_while_the_tracker_is_down_and_releases_later(self):
        sv = self.running_two()
        good = self.tracker_path.read_text()
        self.tracker_path.write_text("{ broken")
        sv.set_halt(Halt(all=True))
        sv.halt_now()
        self.assertEqual(self.stops(), ["A-1", "A-2"])
        self.assertEqual(len(sv.errors), 2)
        self.tracker_path.write_text(good)
        self.assertEqual(self.reconcile(1, sv), [("release", "A-1"), ("release", "A-2")])
        self.assertEqual(self.stops(), ["A-1", "A-2"])
        self.assertNotIn(CLAIMED, self.tickets()["A-1"]["labels"])
        self.assertEqual(sv.running(), {})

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

    def test_a_halt_set_after_planning_starts_nothing(self):
        actions = self.sv.plan(now=0)
        self.sv.set_halt(Halt(all=True))
        self.sv.apply(actions, now=0)
        self.assertEqual(self.launcher.calls, [])

    def test_a_halt_set_during_the_start_stops_that_agent(self):
        self.launcher.start = lambda key: self.sv.set_halt(Halt(all=True))
        self.reconcile(0)
        self.assertEqual(self.stops(), ["A-1"])
        self.assertEqual(self.sv.running(), {})

    def test_resume_picks_up_my_own_halted_ticket_even_with_a_branch(self):
        self.reconcile(0)
        data = self.tickets()
        data["A-1"]["ai_branch"] = True
        self.write_tickets(data)
        self.sv.set_halt(Halt(all=True))
        self.reconcile(1)
        self.sv.set_halt(Halt())
        self.assertEqual(self.reconcile(2), [("start", "A-1")])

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
        update_record(self.sv.state, "A-1", lambda r: r.update(waiting="go-ahead to publish"))
        self.assertEqual(self.reconcile(1), [("flag", "A-1")])
        self.assertEqual(self.reconcile(2), [])
        ticket = self.tickets()["A-1"]
        self.assertIn(ATTENTION, ticket["labels"])
        self.assertIn("Waiting on: go-ahead to publish", ticket["comments"][-1]["text"])
        update_record(self.sv.state, "A-1", lambda r: r.pop("waiting"))
        self.assertEqual(self.reconcile(3), [("clear", "A-1")])
        self.assertNotIn(ATTENTION, self.tickets()["A-1"]["labels"])

    def test_only_one_reconcile_applies_at_a_time(self):
        self.sv.state.mkdir(parents=True, exist_ok=True)
        with open(self.sv.state / "reconcile.lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual([a.kind for a in self.sv.reconcile()], ["skip"])
        self.assertEqual(self.launcher.calls, [])

    def test_unknown_tracker_kind_says_which_exist(self):
        with self.assertRaisesRegex(SystemExit, "file, github, jira"):
            make_tracker({"kind": "trello"})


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
        self.assertEqual(texts[1:], ["Can you also cover empty input?",
                                     "Use the v2 endpoint instead.", "MR pipeline failed"])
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
            (d / "tracker.json").write_text(json.dumps(
                {"tickets": {"A-1": {"repo": "portal", "assignee": ME, "labels": [READY]}}}))
            log = d / "calls.log"
            cfg = d / "factory.toml"
            cfg.write_text(
                f'[supervisor]\nstate_dir = "{d / "state"}"\n'
                f'[scope]\nmode = "mine"\nuser = "{ME}"\nprojects = ["A"]\nrepos = ["portal"]\n'
                f'[tracker]\nkind = "file"\npath = "{d / "tracker.json"}"\n'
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
