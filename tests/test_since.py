import json
import tempfile
import unittest
from pathlib import Path

from factory import extra_since
from factory.board_tab import Source
from factory.store import events_path

NOW = 1_000_000


class SinceTest(unittest.TestCase):
    def since(self, *events):
        with tempfile.TemporaryDirectory() as folder:
            path = events_path(folder)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps({"at": NOW + n, **e}) + "\n" for n, e in enumerate(events)))
            found = extra_since._since(Source("", Path(folder), Path(folder), Path(folder)), NOW + 100)
        return [tuple(one[1:]) for one in json.loads(found)]

    def test_what_ended_or_failed_is_told(self):
        found = self.since(
            {"kind": "retire", "key": "A-1", "reason": "merged and closed"},
            {"kind": "retire", "key": "A-2", "reason": "closed without a merge"},
            {"kind": "wake", "key": "A-3", "ok": False},
            {"kind": "wake", "key": "A-4", "ok": True},
        )
        self.assertEqual(found, [("merged", "A-1"), ("closed", "A-2"), ("failed", "A-3")])

    def test_only_what_still_waits_for_a_person_is_told(self):
        ready = {"kind": "flag", "topic": "ready", "reason": "Ready"}
        asks = {"kind": "flag", "topic": "waiting:x", "reason": "Which?"}
        found = self.since(
            {**asks, "key": "A-1"},
            {"kind": "prompt", "key": "A-1"},
            {**asks, "key": "A-2"},
            {**ready, "key": "A-3"},
            {**ready, "key": "A-4"},
            {"kind": "retire", "key": "A-4", "reason": "merged and closed"},
        )
        self.assertEqual(sorted(found), [("asks", "A-2"), ("merged", "A-4"), ("ready", "A-3")])


if __name__ == "__main__":
    unittest.main()
