"""Moving finished tickets and events from one factory to another."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from factory import history
from factory.store import Finished, done_path, events_path, finished, last_events, write_atomic


def factory(state: Path, tickets: dict[str, float]) -> Path:
    """A state folder in which each ticket started and finished at that time."""
    lines = []
    for key, at in tickets.items():
        task = Finished(
            key=key,
            at=at,
            reason="merged and closed",
            url="",
            title=f"{key} in {state.name}",
            priority="",
            rank=1,
            repos=["app"],
            branch=f"ai/{key}",
            mrs={},
        )
        write_atomic(done_path(state, key), json.dumps(task))
        lines += [
            json.dumps({"at": at - 5, "kind": "start", "key": key}),
            json.dumps({"at": at, "kind": "retire", "key": key}),
        ]
    write_atomic(events_path(state), "\n".join(lines) + "\n")
    return state


class HistoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.here = factory(self.dir / "here", {"app-5": 500.0, "app-1": 100.0})
        self.old = factory(self.dir / "old", {"app-3": 300.0, "app-1": 110.0})

    def titles(self) -> list[str]:
        return [task["title"] for task in finished(self.here)]

    def test_it_adds_what_is_missing_and_keeps_what_is_here(self):
        self.assertEqual(history.add(self.here, [self.old]), (1, 4))
        self.assertEqual(self.titles(), ["app-5 in here", "app-3 in old", "app-1 in here"])

    def test_the_log_is_in_order_so_the_last_activity_is_right(self):
        history.add(self.here, [self.old])
        times = [json.loads(line)["at"] for line in events_path(self.here).read_text().splitlines()]
        self.assertEqual(times, sorted(times))
        last = {key: max(events.values()) for key, events in last_events(self.here).items()}
        self.assertEqual(last, {"app-1": 110.0, "app-3": 300.0, "app-5": 500.0})

    def test_a_second_time_changes_nothing(self):
        history.add(self.here, [self.old])
        before = events_path(self.here).read_text()
        self.assertEqual(history.add(self.here, [self.old]), (0, 0))
        self.assertEqual(events_path(self.here).read_text(), before)

    def test_a_saved_file_brings_every_factory_to_a_new_one(self):
        file, new = self.dir / "all.zip", self.dir / "new"
        self.assertEqual(history.save(file, [self.here, self.old]), (3, 8))
        self.assertEqual(history.add(new, [file]), (3, 8))
        self.assertEqual([task["key"] for task in finished(new)], ["app-5", "app-3", "app-1"])

    def test_a_ticket_waiting_for_its_clean_up_comes_without_that_work(self):
        done_path(self.old, "app-3").rename(self.dir / "moved.json")
        write_atomic(self.old / "cleanup" / "app-3.json", (self.dir / "moved.json").read_text())
        history.add(self.here, [self.old])
        self.assertIn("app-3 in old", self.titles())
        self.assertFalse((self.here / "cleanup").exists())

    def test_another_folder_or_file_is_refused_and_nothing_is_added(self):
        text = self.dir / "note.txt"
        text.write_text("hello")
        for wrong in (self.dir, text):
            with self.subTest(source=wrong.name), self.assertRaises(SystemExit):
                history.add(self.here, [self.old, wrong])
        self.assertEqual(len(self.titles()), 2)

    def test_it_waits_until_the_factory_is_stopped(self):
        config = self.dir / "factory.toml"
        config.write_text(f'[supervisor]\nstate_dir = "{self.here}"\n')
        asked = ["--config", str(config), "add", str(self.old)]
        with (
            mock.patch("factory.local.Local.pid", return_value=7),
            self.assertRaisesRegex(SystemExit, "Stop the factory first"),
        ):
            history.main(asked)
        self.assertEqual(len(self.titles()), 2)
        with redirect_stdout(io.StringIO()) as said:
            self.assertEqual(history.main(asked), 0)
        self.assertIn("Added 1 finished tickets and 4 events", said.getvalue())


if __name__ == "__main__":
    unittest.main()
