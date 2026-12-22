import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from factory import inbox, supervisor
from factory.supervisor import ATTENTION, CLAIM, RELEASED, Halt, Supervisor
from factory.tracker import CLAIMED, READY, FileTracker, Scope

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

    def test_a_heartbeat_after_a_restart_resets_the_count(self):
        self.reconcile(0)
        self.reconcile(4000)
        self.reconcile(8000)
        self.sv.heartbeat("A-1", now=8100)
        self.assertNotIn("restarts", self.sv.running()["A-1"])
        self.assertEqual(self.reconcile(8100 + 3601), [("restart", "A-1")])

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

    def test_backs_off_when_another_agent_claimed_first(self):
        data = self.tickets()
        data["A-3"]["comments"] = [{"at": 1, "author": "carol", "text": f"{CLAIM} carol's factory agent"}]
        self.write_tickets(data)
        self.assertEqual(self.reconcile(5), [("start", "A-3")])
        ticket = self.tickets()["A-3"]
        self.assertNotIn(CLAIMED, ticket["labels"])
        self.assertIn("carol got there first", ticket["comments"][-1]["text"])
        self.assertEqual(self.launcher.calls, [])

    def test_a_released_claim_can_be_taken_again(self):
        data = self.tickets()
        data["A-3"]["comments"] = [
            {"at": 1, "author": "carol", "text": f"{CLAIM} carol's factory agent"},
            {"at": 2, "author": "carol", "text": f"{RELEASED} lease expired."},
        ]
        self.write_tickets(data)
        self.reconcile(5)
        self.assertIn(CLAIMED, self.tickets()["A-3"]["labels"])


class PollTest(SupervisorCase):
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
        self.assertEqual(texts[1:], ["bob: Can you also cover empty input?",
                                     "me: Use the v2 endpoint instead.", "gitlab: MR pipeline failed"])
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
