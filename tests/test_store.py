"""The files the factory's processes share: each is named, and each field listed, only in factory/store.py."""

import ast
import tempfile
import unittest
from pathlib import Path

from factory import store
from factory.store import Finished, Halt, Health, Problem, Record, SeenMR, UpNext, Waiting, Watch

FACTORY = Path(store.__file__).parent
ROOTS = {"state", "state_dir", "control", "control_dir"}
FIELDS = {"record": Record, "r": Record, "old": Record, "watch": Watch, "w": SeenMR}
LOOKUPS = ("get", "pop", "setdefault")


def modules():
    for path in sorted(FACTORY.glob("*.py")):
        if path.name != "store.py":
            yield path.name, ast.parse(path.read_text())


def names(node):
    found = [n for n in ast.walk(node) if isinstance(n, (ast.Name, ast.Attribute))]
    return {n.id if isinstance(n, ast.Name) else n.attr for n in found}


def places(tree):
    """Where code reaches into state_dir or control_dir itself."""
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            base = node.left
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("glob", "rglob", "joinpath", "iterdir")
        ):
            base = node.func.value
        else:
            continue
        inner = [call.args for call in ast.walk(base) if isinstance(call, ast.Call) and names(call.func) != {"Path"}]
        if names(base) & ROOTS and not inner:
            yield ast.unparse(node)


def fields(tree):
    """Every (variable, field) that code uses on a record, a watch or an MR in it."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            found = [node.slice]
            name = node.value.id
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
        ):
            name, how = node.func.value.id, node.func.attr
            found = node.args[:1] if how in LOOKUPS else []
            if how == "update":
                yield from ((name, k.arg) for k in node.keywords if k.arg)
        else:
            continue
        yield from ((name, f.value) for f in found if isinstance(f, ast.Constant))


class OnlyTheStoreTest(unittest.TestCase):
    def test_no_other_module_builds_a_path_in_the_state(self):
        self.assertEqual({name: found for name, tree in modules() if (found := list(places(tree)))}, {})

    def test_every_field_that_is_used_is_listed(self):
        unlisted = {
            (name, var, key)
            for name, tree in modules()
            if "factory.store" in ast.unparse(tree)
            for var, key in fields(tree)
            if var in FIELDS and key not in FIELDS[var].__annotations__
        }
        self.assertEqual(unlisted, set())

    def test_the_checks_see_what_they_are_for(self):
        tree = ast.parse(
            "self.state / 'health.json'\nPath(state_dir).glob('*')\nslots_dir(self.state) / 'a'\n"
            "record['typo']\nr.update(typo=1)\nwatch.get('typo')"
        )
        self.assertEqual(list(places(tree)), ["self.state / 'health.json'", "Path(state_dir).glob('*')"])
        self.assertEqual(sorted(fields(tree)), [("r", "typo"), ("record", "typo"), ("watch", "typo")])


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def test_what_is_written_is_read_back(self):
        health = Health(at=5, problems=[Problem(key="A-1", text="Jira did not answer", service="Jira", since=3)])
        ready = UpNext(
            at=5,
            auto=True,
            tickets=[
                Waiting(
                    key="A-1",
                    title="Fix",
                    priority="High",
                    rank=1,
                    status="To Do",
                    url="u",
                    repos=["portal"],
                    created=2,
                    waits_for=["A-2"],
                )
            ],
        )
        limits = store.Limits(
            at=5,
            models=[
                store.Model(
                    model="m",
                    name="M",
                    chosen=True,
                    shares=[],
                    limits=[store.ModelLimit(unit="requests", per="", limit=2, left=1)],
                )
            ],
        )
        halt = Halt(repos=["portal"], tickets=["A-1"])
        for write, read, value in (
            (store.write_health, store.read_health, health),
            (store.write_up_next, store.read_up_next, ready),
            (store.write_limits, store.read_limits, limits),
            (
                store.write_usage,
                store.read_usage,
                store.Usage(at=5, windows={"five_hour": store.Window(used=24, resets=9)}),
            ),
            (store.write_halt, store.read_halt, halt),
        ):
            with self.subTest(read.__name__):
                write(self.state, value)
                self.assertEqual(read(self.state), value)

    def test_a_file_that_is_missing_damaged_or_from_an_older_version_is_read_with_defaults(self):
        for text in (None, "{ half", "[]", "{}"):
            with self.subTest(text):
                for path in (store.health_path, store.up_next_path, store.limits_path) if text else ():
                    path(self.state).write_text(text)
                self.assertEqual(store.read_health(self.state), {"at": 0, "problems": []})
                self.assertEqual(store.read_up_next(self.state), {"at": 0, "auto": False, "tickets": []})
                self.assertEqual(store.read_limits(self.state), {"at": 0, "models": []})
        store.limits_path(self.state).write_text('{"at": 1, "models": [{"model": "m", "name": "M", "left": 1}]}')
        self.assertEqual(store.read_limits(self.state), {"at": 1, "models": []})
        store.up_next_path(self.state).write_text('{"at": 1, "tickets": [{"key": "A-1"}]}')
        self.assertEqual(store.read_up_next(self.state)["tickets"][0]["repos"], [])
        store.health_path(self.state).write_text('{"at": 1, "problems": [{"key": "", "text": "t"}]}')
        self.assertEqual(
            store.read_health(self.state)["problems"], [{"key": "", "text": "t", "service": "", "since": 0}]
        )

    def test_a_closed_ticket_stays_done_after_it_is_cleaned_up(self):
        task = Finished(
            key="A-1",
            at=5,
            reason="merged and closed",
            url="u",
            title="Fix",
            priority="High",
            rank=1,
            repos=["portal"],
            branch="ai/A-1",
            mrs={"portal MR 1": "u"},
        )
        store.write_finished(self.state, task)
        self.assertEqual((store.to_clean_up(self.state), store.read_cleanup(self.state, "A-1")), (["A-1"], task))
        self.assertEqual([store.cleaned_up(self.state, "A-1") for _ in range(2)], [True, False])
        self.assertEqual((store.to_clean_up(self.state), store.finished(self.state)), ([], [task]))

    def test_a_second_pass_does_not_start_while_one_runs(self):
        with store.one_pass(self.state) as first, store.one_pass(self.state, wait=False) as second:
            self.assertEqual((first, second), (True, False))
        with store.one_pass(self.state, wait=False) as third:
            self.assertTrue(third)


class LabelSetTest(unittest.TestCase):
    def test_the_labels_cannot_change_under_a_held_ticket(self):
        with tempfile.TemporaryDirectory() as folder:
            store.keep_label_set(folder, "ai-test", "ai")
            store.write_record(folder, "A-1", {"key": "A-1"})
            store.keep_label_set(folder, "ai-test", "ai")
            with self.assertRaisesRegex(SystemExit, "was ai-test when A-1 was claimed"):
                store.keep_label_set(folder, "ai", "ai")
            store.delete_record(folder, "A-1")
            store.keep_label_set(folder, "ai", "ai")

    def test_a_factory_from_before_label_sets_has_the_real_ones(self):
        with tempfile.TemporaryDirectory() as folder:
            store.write_record(folder, "A-1", {"key": "A-1"})
            store.keep_label_set(folder, "ai", "ai")
            with self.assertRaises(SystemExit):
                store.keep_label_set(folder, "ai-test", "ai")


if __name__ == "__main__":
    unittest.main()
