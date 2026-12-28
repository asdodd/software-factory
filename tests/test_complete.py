"""Finished tickets that a person's factories tell each other about through the ticket tool."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

from factory import complete, history
from factory.lifecycle import Launcher
from factory.store import MERGED, MERGED_OPEN, Finished, finished, to_clean_up, update_record, write_done, write_watch
from factory.supervisor import Supervisor
from factory.tracker import CLAIMED, COMPLETE, READY, FileTracker, Scope, ServiceError

SCOPE = Scope("mine", "me", frozenset({"A"}), frozenset({"portal"}))
MRS = {"portal MR 7": "https://x/7"}


class Still(Launcher):
    def __init__(self):
        super().__init__([], [])

    def _run(self, cmd, key):
        pass


class CompleteTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.path = self.dir / "tracker.json"
        self.write({"A-1": self.ticket()})
        self.laptop, self.studio = self.factory("laptop"), self.factory("studio")

    def ticket(self, **more):
        return {"repo": "portal", "title": "Fix it", "labels": [READY], "assignee": "me", "priority": "High", **more}

    def write(self, tickets):
        self.path.write_text(json.dumps({"tickets": tickets}))

    def raw(self, key="A-1"):
        return json.loads(self.path.read_text())["tickets"][key]

    def change(self, **more):
        self.write({"A-1": {**self.raw(), **more}})

    def factory(self, name):
        return Supervisor(FileTracker(self.path, "me"), Still(), self.dir / name, scope=SCOPE, auto_claim=False)

    def finish(self, closed):
        self.laptop.claim("A-1")
        update_record(self.laptop.state, "A-1", lambda r: r.update(clones={"my-laptop": "/home/me/kit"}))
        write_watch(self.laptop.state, "A-1", {"title": "Fix it", "mrs": {n: {"url": u} for n, u in MRS.items()}})
        self.change(closed=closed, merged=closed)
        reason = MERGED if closed else MERGED_OPEN
        self.laptop.lifecycle._do_retire(mock.Mock(key="A-1", reason=reason), 1_700_000_000.0)

    def test_the_other_factory_lists_what_this_one_finished(self):
        for closed, reason in ((True, MERGED), (False, MERGED_OPEN)):
            with self.subTest(reason):
                self.setUp()
                self.finish(closed)
                self.studio.reconcile()
                (there,), (here,) = finished(self.studio.state), finished(self.laptop.state)
                self.assertEqual((there["reason"], there["mrs"]), (reason, MRS))
                same = ("key", "at", "title", "repos", "branch", "mrs", "reason")
                self.assertEqual([there[k] for k in same], [here[k] for k in same])
                self.assertEqual(there["priority"], "High")
                self.assertEqual(to_clean_up(self.studio.state), [])
                self.assertEqual(self.studio.errors, [])

    def test_the_ticket_does_not_say_where_the_clones_are(self):
        self.finish(True)
        self.assertIn(COMPLETE, self.raw()["labels"])
        said = self.raw()["comments"][-1]["text"]
        self.assertTrue(said.startswith("[factory] finished:"))
        self.assertNotIn("laptop", said)
        self.assertNotIn("/home", said)

    def test_only_this_persons_word_is_taken(self):
        said = complete.comment(Finished(**{**self.done("A-1"), "mrs": MRS}))
        self.write({
            "A-1": self.ticket(labels=[COMPLETE], comments=[{"at": 1, "author": "eve", "text": said}]),
            "A-2": self.ticket(labels=[COMPLETE], assignee="ann", comments=[{"at": 1, "author": "me", "text": said}]),
            "B-1": self.ticket(labels=[COMPLETE], comments=[{"at": 1, "author": "me", "text": said}]),
        })
        self.studio.reconcile()
        self.assertEqual(finished(self.studio.state), [])

    def test_a_link_that_is_no_web_address_is_dropped(self):
        said = "[factory] finished: every MR is merged.\n\n- finished: soon\n- portal MR 7: javascript:alert(1)"
        ticket = self.laptop.tracker.get("A-1")
        task = complete.read(ticket, [{"at": 5.0, "author": "me", "text": said}], "me")
        self.assertEqual((task["mrs"], task["at"], task["branch"]), ({}, 5.0, "ai/A-1"))

    def test_a_ticket_worked_on_again_is_no_longer_complete(self):
        self.finish(False)
        self.laptop.tracker.remove_label("A-1", CLAIMED)
        self.studio.claim("A-1")
        self.assertEqual(sorted(self.raw()["labels"]), [CLAIMED, READY])

    def test_a_locked_ticket_does_not_keep_its_agent(self):
        with mock.patch.object(self.laptop.tracker, "add_label") as add:
            self.laptop.claim("A-1")
            add.side_effect = ServiceError("Jira refused")
            self.laptop.lifecycle._do_retire(mock.Mock(key="A-1", reason=MERGED), 9.0)
        self.assertEqual([t["key"] for t in finished(self.laptop.state)], ["A-1"])
        self.assertIn("marking A-1 as complete", self.laptop.errors[-1])

    def done(self, key, reason=MERGED):
        return {
            "key": key,
            "at": 60.0,
            "reason": reason,
            "url": "",
            "title": key,
            "priority": "",
            "rank": 1,
            "repos": ["portal"],
            "branch": f"ai/{key}",
            "mrs": {},
        }

    def test_many_are_added_a_few_at_a_time_and_then_only_new_ones_are_looked_for(self):
        said = complete.comment(self.done("A-1"))
        comments = [{"at": 1, "author": "me", "text": said}]
        many = complete.AT_ONCE + 5
        self.write({f"A-{n}": self.ticket(labels=[COMPLETE], comments=comments) for n in range(1, many + 1)})
        finder, seen = self.studio.elsewhere, []
        with mock.patch.object(self.studio.tracker, "completed", wraps=self.studio.tracker.completed) as asked:
            for now in (1000, 1060, 1120, 1060 + complete.LOOK_SECONDS):
                finder.look(now)
                seen.append(len(finished(self.studio.state)))
        self.assertEqual(seen, [complete.AT_ONCE, many, many, many])
        self.assertEqual([call.args[1] for call in asked.call_args_list], [True, True, False])

    def test_what_was_finished_before_is_marked_only_with_a_yes(self):
        self.write({"A-1": self.ticket(closed=True), "A-2": self.ticket(labels=[COMPLETE]), "A-3": self.ticket()})
        for key, reason in (("A-1", MERGED_OPEN), ("A-2", MERGED), ("A-3", "closed without a merge"), ("A-4", MERGED)):
            write_done(self.laptop.state, self.done(key, reason))
        before = self.path.read_text()
        with redirect_stdout(io.StringIO()) as out, mock.patch.object(history, "BETWEEN_SECONDS", 0):
            self.assertEqual(history.share(self.laptop.tracker, self.laptop.state, False), ["A-1"])
            self.assertEqual(self.path.read_text(), before)
            self.assertEqual(history.share(self.laptop.tracker, self.laptop.state, True), ["A-1"])
        self.assertIn("A-4 was left out", out.getvalue())
        self.studio.reconcile()
        self.assertEqual([(t["key"], t["at"]) for t in finished(self.studio.state)], [("A-1", 60.0)])

    def test_another_factory_without_a_scope_looks_for_nothing(self):
        self.studio.scope = replace(SCOPE, user="")
        with mock.patch.object(self.studio.tracker, "completed") as asked:
            self.studio.elsewhere.look(1000)
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
