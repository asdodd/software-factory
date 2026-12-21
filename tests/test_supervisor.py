import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from factory import inbox, supervisor
from factory.supervisor import Halt, Supervisor
from factory.tracker import CLAIMED, READY, FileTracker


class RecordingLauncher:
    def __init__(self):
        self.calls = []

    def start(self, key):
        self.calls.append(("start", key))

    def stop(self, key):
        self.calls.append(("stop", key))


class SupervisorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.tracker_path = self.dir / "tracker.json"
        self.write_tickets({
            "A-1": {"repo": "portal", "labels": [READY]},
            "A-2": {"repo": "billing", "labels": [READY]},
            "A-3": {"repo": "portal", "labels": ["other"]},
        })
        self.tracker = FileTracker(self.tracker_path)
        self.launcher = RecordingLauncher()
        self.sv = Supervisor(self.tracker, self.launcher, self.dir / "state", max_tickets=1, lease_minutes=60)

    def tearDown(self):
        self.tmp.cleanup()

    def write_tickets(self, tickets):
        self.tracker_path.write_text(json.dumps({"tickets": tickets}))

    def tickets(self):
        return json.loads(self.tracker_path.read_text())["tickets"]

    def reconcile(self, now):
        actions = self.sv.plan(now=now)
        self.sv.apply(actions, now=now)
        return [(a.kind, a.key) for a in actions]

    def test_plan_alone_changes_nothing(self):
        self.assertEqual([(a.kind, a.key) for a in self.sv.plan(now=0)], [("start", "A-1")])
        self.assertEqual(self.launcher.calls, [])
        self.assertNotIn(CLAIMED, self.tickets()["A-1"]["labels"])

    def test_starts_one_agent_and_claims_it(self):
        self.assertEqual(self.reconcile(0), [("start", "A-1")])
        self.assertIn(CLAIMED, self.tickets()["A-1"]["labels"])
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

    def test_skips_claimed_and_labelled_tickets(self):
        self.write_tickets({
            "A-1": {"labels": [READY, CLAIMED]},
            "A-2": {"labels": [READY, "ai-task::failed"]},
            "A-4": {"labels": [READY]},
        })
        self.assertEqual(self.reconcile(0), [("start", "A-4")])

    def test_expired_lease_releases_claim_and_frees_the_slot(self):
        self.reconcile(0)
        self.sv.heartbeat("A-1", now=1800)
        self.assertEqual(self.reconcile(3000), [])
        actions = self.reconcile(1800 + 3601)
        self.assertEqual(actions, [("stop", "A-1"), ("start", "A-2")])
        ticket = self.tickets()["A-1"]
        self.assertNotIn(CLAIMED, ticket["labels"])
        self.assertIn("lease expired", ticket["comments"][0])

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


class CliTest(unittest.TestCase):
    def test_halt_persists_and_stops_running_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "tracker.json").write_text(json.dumps({"tickets": {"A-1": {"labels": [READY]}}}))
            log = d / "calls.log"
            cfg = d / "factory.toml"
            cfg.write_text(
                f'[supervisor]\nstate_dir = "{d / "state"}"\n'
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
            self.assertEqual(log.read_text().split("\n")[:2], ["start A-1", "stop A-1"])
            self.assertTrue(json.loads((d / "state" / "halt.json").read_text())["all"])


if __name__ == "__main__":
    unittest.main()
