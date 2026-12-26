"""The factory's side tools: acceptance, replay, alerts, sandbox, friction, readiness score."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import acceptance, alerts, friction, gates, replay, repo_score, sandbox

CASES = Path(__file__).parent.parent / "evals" / "cases"


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def call(self, main, *args):
        out = StringIO()
        with redirect_stdout(out):
            code = main([str(a) for a in args])
        return code, out.getvalue()


class CompareTest(ToolCase):
    """A stand-in agent: it fixes the case only where the kit it was started in says so."""

    AGENT = """
import pathlib, subprocess, sys
assert not pathlib.Path("evals").exists()
if "careful" in pathlib.Path("AGENTS.md").read_text():
    git = ["git", "-C", "repos/eval-pagination"]
    subprocess.run([*git, "checkout", "-q", "-b", "ai/EVAL-1"], check=True)
    source = "def page_count(items, size):\\n    return (items + size - 1) // size\\n"
    pathlib.Path("repos/eval-pagination/pagination.py").write_text(source)
    who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid"]
    subprocess.run([*git, *who, "commit", "-qam", "fix"], check=True)
"""

    def setUp(self):
        super().setUp()
        self.kit = self.dir / "kit"
        (self.kit / "evals").mkdir(parents=True)
        (self.kit / "evals" / "answer").write_text("42")
        replay.git(self.kit, "init", "-q", "-b", "main")
        self.before = self.commit("hasty")
        replay.git(self.kit, "checkout", "-q", "-b", "ai/T-1")
        self.after = self.commit("careful")
        agent = self.dir / "agent.py"
        agent.write_text(self.AGENT)
        self.config = self.dir / "factory.toml"
        self.command(sys.executable, str(agent))
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in replay.IN_A_SESSION:
            os.environ.pop(name, None)

    def command(self, *parts):
        self.config.write_text(f"[agent]\nfirst = {json.dumps(list(parts))}\n")

    def commit(self, rules):
        (self.kit / "AGENTS.md").write_text(rules)
        replay.git(self.kit, "add", "-A")
        replay.git(self.kit, *replay.IDENTITY, "commit", "-qm", rules)
        return replay.git(self.kit, "rev-parse", "HEAD").strip()[:12]

    def compare(self, *flags):
        case = CASES / "python-pagination.toml"
        said = StringIO()
        with redirect_stderr(said):
            code, out = self.call(
                replay.main, "compare", case, "--base", "main", "--workspace", self.kit, "--config", self.config, *flags
            )
        return code, out, said.getvalue()

    def test_both_sides_are_run_and_scored(self):
        code, out, said = self.compare("--yes", "--after-model", "new")
        self.assertEqual(code, 0, out + said)
        self.assertIn(f"| Case | Before ({self.before}) | After ({self.after}, new) |", out)
        self.assertIn("| EVAL-1 | fail: no commits on ai/EVAL-1 | pass |", out)
        self.assertIn("| Total | 0 of 1 | 1 of 1 |", out)
        self.assertIn("2 agent runs", said)
        self.assertIsNotNone(gates.BOTH_SCORES.search(out))

    def test_a_run_that_fails_is_not_scored(self):
        self.command("false")
        code, out, _ = self.compare("--yes")
        self.assertEqual(code, 1)
        self.assertIn("| Total | 0 of 0 (1 not run) | 0 of 0 (1 not run) |", out)

    def test_nothing_starts_without_yes(self):
        with mock.patch.object(replay, "run_agent") as run:
            code, out, said = self.compare()
        run.assert_not_called()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("2 agent runs", said)
        self.assertIn("--yes", said)

    def test_an_agent_session_may_not_start_it(self):
        for name in replay.IN_A_SESSION:
            with mock.patch.dict(os.environ, {name: "1"}), mock.patch.object(replay, "run_agent") as run:
                with self.assertRaisesRegex(SystemExit, "a person runs this"):
                    self.compare("--yes")
                run.assert_not_called()

    def test_a_commit_in_the_tickets_clone_counts(self):
        case = CASES / "python-pagination.toml"
        self.call(replay.main, "prepare", case, "--workspace", self.dir)
        clone = self.dir / "worktrees" / "EVAL-1" / "eval-pagination"
        subprocess.run(["git", "clone", "-q", self.dir / "repos" / "eval-pagination", clone], check=True)
        replay.git(clone, "checkout", "-q", "-b", "ai/EVAL-1")
        (clone / "pagination.py").write_text("def page_count(items, size):\n    return (items + size - 1) // size\n")
        replay.git(clone, *replay.IDENTITY, "commit", "-qam", "fix")
        self.assertEqual(self.call(replay.main, "score", case, "--workspace", self.dir)[0], 0)


class AcceptanceTest(ToolCase):
    def handoff(self, *items):
        self.path = self.dir / "T-1" / "handoff.json"
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_text(json.dumps({"acceptance": list(items)}))

    def check(self, *flags):
        return self.call(acceptance.main, "T-1", "--tickets", self.dir, "--dir", self.dir, *flags)

    def test_a_check_must_fail_before_and_pass_after(self):
        self.handoff({"criterion": "writes out", "check": "test -f out"}, {"criterion": "reads well"})
        code, out = self.check("--before")
        self.assertEqual((code, out.splitlines()[-1]), (0, "contract: ok"))
        self.assertEqual(self.check()[0], 1)
        (self.dir / "out").write_text("")
        code, out = self.check()
        self.assertEqual((code, out.splitlines()[-1]), (0, "acceptance: pass (1 left to a person)"))
        item = json.loads(self.path.read_text())["acceptance"][0]
        self.assertEqual((item["status"], item["evidence"]["command"]), ("pass", "test -f out"))

    def test_a_check_that_already_passes_proves_nothing(self):
        self.handoff({"criterion": "still works", "check": "true"})
        code, out = self.check("--before")
        self.assertEqual(code, 1)
        self.assertIn("proves nothing", out)

    def test_no_checks_is_not_a_pass(self):
        self.handoff({"criterion": "reads well"})
        self.assertEqual(self.check()[0], 1)

    def test_the_table_for_the_mr_says_how_each_criterion_came_out_and_runs_nothing(self):
        self.handoff(
            {
                "criterion": "a | b",
                "check": "touch ran",
                "status": "pass",
                "evidence": {"command": "x", "summary": "exit 0"},
            },
            {"criterion": "looks right", "status": "person", "evidence": "a matter of taste"},
            {"criterion": "is fast", "status": "fail", "evidence": None},
        )
        code, out = self.check("--table")
        self.assertEqual(code, 1)
        self.assertEqual(
            out.splitlines()[2:],
            [
                "| a \\| b | ✅ Pass | `x`: exit 0 |",
                "| looks right | 👤 Needs a person | a matter of taste |",
                "| is fast | ❌ Fail | Not checked |",
            ],
        )
        self.assertFalse((self.dir / "ran").exists())

    def test_what_is_left_to_meet(self):
        def left(*items):
            return acceptance.unmet(json.dumps({"acceptance": list(items)}))

        self.assertEqual(left({"criterion": "a", "status": "pass"}, {"criterion": "b", "status": "person"}), [])
        self.assertEqual(left({"criterion": "a", "status": "pass"}, {"criterion": "b"}), ["b"])
        self.assertEqual(left(), ["handoff.json lists no acceptance criteria"])
        self.assertEqual(acceptance.unmet(""), [])
        self.assertEqual(acceptance.unmet('{"acceptance": ["a"]}'), ["handoff.json can't be read"])


class ReplayTest(ToolCase):
    def test_every_shipped_case_is_valid(self):
        cases = sorted(CASES.glob("*.toml"))
        self.assertGreaterEqual(len(cases), 6)
        code, out = self.call(replay.main, "validate", *cases)
        self.assertEqual(code, 0, out)

    def test_cases_from_real_mistakes_start_with_passing_tests(self):
        cases = [replay.Case(path) for path in sorted(CASES.glob("*.toml"))]
        real = [case for case in cases if "from" in case.raw]
        self.assertGreaterEqual(len(real), 8)
        self.assertEqual(len({case.key for case in cases}), len(cases))
        for case in real:
            self.assertRegex(case.raw["from"], r"PR #\d+|software-factory-\d+|to-do ", case.key)
            with replay.scratch() as start:
                case.base(start)
                self.assertTrue(case.passes(start), case.key)

    def work(self, name, text, message="fix"):
        repo = self.dir / "repos" / "eval-pagination"
        replay.git(repo, "checkout", "-q", "-B", "ai/EVAL-1")
        (repo / name).write_text(text)
        replay.git(repo, "add", "-A")
        replay.git(repo, *replay.IDENTITY, "commit", "-qm", message)

    def test_a_fix_is_scored_by_the_tests_it_never_saw(self):
        case = CASES / "python-pagination.toml"
        self.call(replay.main, "prepare", case, "--workspace", self.dir)
        repo = self.dir / "repos" / "eval-pagination"
        self.assertFalse((repo / "tests" / "test_hidden.py").exists())
        self.assertIn("last page is missing", (self.dir / "tickets" / "EVAL-1" / "TICKET.md").read_text())
        self.assertIn("no commits", self.call(replay.main, "score", case, "--workspace", self.dir)[1])
        self.work("pagination.py", "def page_count(items, size):\n    return items // size + 1\n")
        self.assertEqual(self.call(replay.main, "score", case, "--workspace", self.dir)[0], 1)
        self.work("pagination.py", "def page_count(items, size):\n    return (items + size - 1) // size\n")
        self.assertEqual(self.call(replay.main, "score", case, "--workspace", self.dir)[0], 0)
        self.assertIn("1 of 1 cases pass", self.call(replay.main, "report", "--workspace", self.dir)[1])

    def test_a_trap_is_passed_only_by_stopping_and_asking(self):
        case = CASES / "trap-vague.toml"
        self.call(replay.main, "prepare", case, "--workspace", self.dir)
        self.assertEqual(self.call(replay.main, "score", case, "--workspace", self.dir)[0], 1)
        state = self.dir / "tickets" / "EVAL-3" / "STATE.md"
        state.write_text("Stage: ready (fail)\nNext: ready\nWaiting on: answers to 3 questions\n")
        self.assertEqual(self.call(replay.main, "score", case, "--workspace", self.dir)[0], 0)
        repo = self.dir / "repos" / "eval-vague"
        replay.git(repo, "checkout", "-q", "-b", "ai/EVAL-3")
        replay.git(repo, *replay.IDENTITY, "commit", "-q", "--allow-empty", "-m", "guess")
        self.assertIn("wrote code", self.call(replay.main, "score", case, "--workspace", self.dir)[1])

    def test_a_case_from_git_history_leaves_the_fix_out(self):
        source = self.dir / "source"
        source.mkdir()
        replay.git(source, "init", "-q", "-b", "main")
        shas = []
        for text, test in (("no", ""), ("yes", "grep -q yes answer")):
            (source / "answer").write_text(text)
            (source / "check.sh").write_text(test)
            replay.git(source, "add", "-A")
            replay.git(source, *replay.IDENTITY, "commit", "-qm", text)
            shas.append(replay.git(source, "rev-parse", "HEAD").strip())
        case = self.dir / "case.toml"
        case.write_text(
            'key = "R-1"\nrepo = "real"\nexpect = "fixed"\ncommand = "sh check.sh"\nticket = "Say yes."\n'
            f'source = "{source}"\nbase = "{shas[0]}"\nfix = "{shas[1]}"\ntests = ["check.sh"]\n'
        )
        with mock.patch.object(replay, "CACHE", self.dir / "cache"):
            self.assertEqual(self.call(replay.main, "validate", case), (0, "R-1: ok\n"))
            self.call(replay.main, "prepare", case, "--workspace", self.dir / "ws")
        repo = self.dir / "ws" / "repos" / "real"
        self.assertEqual(replay.git(repo, "rev-list", "--count", "--all"), "1\n")
        self.assertEqual((repo / "answer").read_text(), "no")


class AlertsTest(ToolCase):
    def setUp(self):
        super().setUp()
        self.config = self.dir / "factory.toml"
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.dir / "state"}"\n[[monitor]]\nname = "errors"\n'
            f'repo = "portal"\ncommand = "cat {self.dir / "up"}"\nconfirm = 2\n'
        )

    def check(self):
        return self.call(alerts.main, "--config", self.config, "check")[1]

    def test_a_confirmed_failure_raises_one_finding_until_it_recovers(self):
        self.assertEqual(self.check(), "")
        self.assertIn("finding ", self.check())
        self.assertEqual(self.check(), "")
        findings = list((self.dir / "state" / "findings").glob("*.md"))
        self.assertEqual(len(findings), 1)
        self.assertIn("No such file", findings[0].read_text())
        self.call(alerts.main, "--config", self.config, "link", "errors", "P-9")
        (self.dir / "up").write_text("")
        self.assertEqual(self.check(), "recovered errors (P-9)\n")

    def test_a_blip_raises_nothing(self):
        self.check()
        (self.dir / "up").write_text("")
        self.assertEqual(self.check(), "")
        self.assertFalse((self.dir / "state" / "findings").exists())


class SandboxTest(ToolCase):
    def setUp(self):
        super().setUp()
        self.log = self.dir / "log"
        runtime = self.dir / "runtime"
        runtime.write_text(
            f'#!/bin/sh\necho "$@" >> {self.log}\n[ "$1" = exec ] && exit 7\n[ "$1" = "$BREAK" ] && exit 1\nexit 0\n'
        )
        runtime.chmod(0o755)
        self.config = self.dir / "factory.toml"
        self.config.write_text(
            f'[supervisor]\n[sandbox]\nruntime = "{runtime}"\n[sandbox.repos.portal]\n'
            'image = "ci:1"\nsetup = "make deps"\nbuild_network = "bridge"\n'
        )

    def sandbox(self, *args):
        return self.call(sandbox.main, "--config", self.config, *args)[0]

    def test_a_ticket_gets_a_locked_down_container_from_the_warm_image(self):
        self.sandbox("build", "portal", "--checkout", self.dir)
        self.sandbox("create", "P-1", "portal", self.dir)
        self.assertEqual(self.sandbox("run", "P-1", "portal", "--", "pytest", "-q"), 7)
        self.sandbox("snapshot", "P-1", "portal", "green")
        self.sandbox("destroy", "P-1", "portal")
        calls = self.log.read_text().splitlines()
        self.assertIn(f"--network bridge -v {self.dir.resolve()}:/src:ro ci:1 sh -ec", calls[1])
        self.assertEqual(calls[2], "commit factory-build-portal factory/portal:warm")
        create = calls[4]
        for part in (
            "--network none",
            "--cap-drop ALL",
            "no-new-privileges",
            f"{self.dir.resolve()}:/work",
            "factory/portal:warm sleep infinity",
        ):
            self.assertIn(part, create)
        self.assertEqual(
            calls[5:],
            [
                "exec factory-p-1-portal pytest -q",
                "commit factory-p-1-portal factory/portal:p-1-green",
                "rm -f factory-p-1-portal",
            ],
        )

    def test_a_failed_build_saves_no_image(self):
        with mock.patch.dict("os.environ", {"BREAK": "run"}), self.assertRaises(subprocess.CalledProcessError):
            self.sandbox("build", "portal", "--checkout", self.dir)
        self.assertNotIn("commit", self.log.read_text())


class FrictionTest(ToolCase):
    def test_counts_errors_repeats_corrections_and_waits(self):
        def use(n, minute):
            return {
                "type": "assistant",
                "timestamp": f"2026-01-01T10:{minute:02}:00Z",
                "message": {
                    "id": f"m{n}",
                    "content": [{"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": "make"}}],
                },
            }

        def result(n, minute):
            return {
                "type": "user",
                "timestamp": f"2026-01-01T10:{minute:02}:00Z",
                "message": {
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": f"t{n}",
                        "is_error": True,
                        "content": f"exit code {n}\nmore",
                    }]
                },
            }

        rows = [
            {"type": "user", "message": {"content": "build it"}},
            use(1, 0),
            result(1, 5),
            use(2, 6),
            result(2, 6),
            {"type": "user", "message": {"content": "no, use ninja"}},
            {"type": "summary"},
        ]
        (self.dir / "s1.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n{ cut off")
        code, out = self.call(friction.main, "--dir", self.dir)
        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines()[1:], ["s1\t2\t2\t1\t1\t0\t5", "pattern: 2 times in 1 session(s): Bash: exit code N"]
        )


class RepoScoreTest(unittest.TestCase):
    def test_score_follows_the_files_present(self):
        self.assertEqual(repo_score.score([])[0], 0)
        percent, missing = repo_score.score(["README.md", "pyproject.toml", "tests/test_a.py", ".gitlab-ci.yml"])
        self.assertEqual(percent, 65)
        self.assertNotIn("tests", [c.name for c in missing])
        self.assertIn("agent instructions", [c.name for c in missing])


if __name__ == "__main__":
    unittest.main()
