import json
import os
import stat
import tempfile
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from factory import catalog, extra_models_left
from factory.board_tab import Source
from factory.hook import FACTORY_RUN
from factory.store import Limits, Model, write_limits
from tests.test_trackers import FakeService

CLAUDE = """#!/usr/bin/env python3
import json, sys, time
asked = json.loads(sys.stdin.readline())
print("not json", flush=True)
print(json.dumps({"type": "system"}), flush=True)
models = [
    {"value": "default", "resolvedModel": "claude-opus-5-6", "displayName": "Default (recommended)",
     "supportedEffortLevels": ["max", "low", "high"]},
    {"value": "opus", "resolvedModel": "claude-opus-5-6", "displayName": "Opus"},
    {"value": "haiku", "resolvedModel": "claude-haiku-5-5", "displayName": "Haiku"},
]
print(json.dumps({"type": "control_response", "response": {"request_id": asked["request_id"],
    "response": {"models": models}}}), flush=True)
time.sleep(60)
"""
CODEX = """#!/usr/bin/env python3
import json, sys
assert sys.argv[1:] == ["debug", "models"]
level = [{"effort": "medium"}, {"effort": "low"}]
print(json.dumps({"models": [
    {"slug": "gpt-luna", "display_name": "GPT Luna", "supported_reasoning_levels": level, "visibility": "list"},
    {"slug": "secret", "visibility": "hide"},
]}))
"""


class CatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.config = self.dir / "factory.toml"
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(catalog.KEY, None)
        os.environ.pop(FACTORY_RUN, None)

    def program(self, name, text):
        path = self.dir / name
        path.write_text(text)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.dir}"\n[agent]\nfirst = {json.dumps([str(path), "-p", "x"])}\n'
        )
        return [str(path)]

    def test_claude_code_is_asked_without_a_prompt_and_ended(self):
        found = catalog.from_claude(self.program("claude", CLAUDE))
        self.assertEqual([one["model"] for one in found], ["claude-opus-5-6", "claude-haiku-5-5"])
        self.assertEqual(found[0]["efforts"], ["low", "high", "max"])
        self.assertEqual((found[1]["name"], found[1]["efforts"]), ("Haiku", []))

    def test_codex_lists_only_what_a_person_may_pick(self):
        [one] = catalog.from_codex(self.program("codex", CODEX))
        self.assertEqual((one["model"], one["efforts"]), ("gpt-luna", ["low", "medium"]))

    def test_the_api_is_read_page_by_page(self):
        def models(match, query, body):
            if query.get("after_id") == "claude-opus-5-6":
                return {"data": [{"id": "claude-haiku-5-5"}], "has_more": False}
            effort = {"supported": True, "low": {"supported": True}, "max": {"supported": False}}
            first = {"id": "claude-opus-5-6", "display_name": "Opus", "capabilities": {"effort": effort}}
            return {"data": [first, {"id": "old", "lifecycle": "retired"}], "has_more": True, "last_id": first["id"]}

        service = FakeService({("GET", "/v1/models"): models}, "x-api-key")
        self.addCleanup(service.close)
        with mock.patch.dict(os.environ, {catalog.KEY: "k"}):
            found = catalog.from_api(service.url)
        self.assertEqual([one["model"] for one in found], ["claude-opus-5-6", "claude-haiku-5-5"])
        self.assertEqual(found[0]["efforts"], ["low"])
        self.assertNotIn("efforts", found[1])

    def test_what_was_found_is_kept_when_the_program_fails_later(self):
        self.program("codex", CODEX)
        self.assertEqual(catalog.command(str(self.config)), "Found 1 models from Codex.")
        self.program("codex", "#!/bin/sh\nexit 3\n")
        self.assertIn("But Codex: its list couldn't be read", catalog.command(str(self.config)))
        self.assertEqual([one["model"] for one in catalog.kept(self.dir)["models"]], ["gpt-luna"])

    def test_the_supervisor_looks_once_a_day_and_again_an_hour_after_a_failure(self):
        self.program("codex", CODEX)
        self.assertTrue(catalog.tend(str(self.config), 100_000))
        self.assertFalse(catalog.tend(str(self.config), 100_000 + 86_399))
        self.program("codex", "#!/bin/sh\nexit 3\n")
        self.assertTrue(catalog.tend(str(self.config), 200_000))
        self.assertFalse(catalog.tend(str(self.config), 200_000 + 3599))
        self.assertTrue(catalog.tend(str(self.config), 200_000 + 3600))

    def listing(self, *slugs, ranking=("gpt-luna", "gpt-sol"), work=""):
        """A Codex that lists these, with a ranking saved beside it."""
        models = [{"slug": slug} for slug in slugs]
        self.program("codex", f"#!/bin/sh\ncat <<'END'\n{json.dumps({'models': models})}\nEND\n")
        with self.config.open("a") as file:
            file.write(f'[agent.models]\nwork = "{work}"\n[agent.choose]\nranking = {json.dumps(list(ranking))}\n')

    def ranked(self):
        return tomllib.loads(self.config.read_text())["agent"]["choose"]["ranking"]

    def left(self):
        return [one["model"] for one in catalog.kept(self.dir)["left"]]

    def test_a_model_its_tool_stopped_listing_leaves_the_ranking_and_is_named(self):
        self.listing("gpt-luna", "gpt-sol", "gpt-new")
        catalog.command(str(self.config))
        self.assertEqual(self.ranked(), ["gpt-luna", "gpt-sol"])
        write_limits(
            self.dir, Limits(at=1, models=[Model(model="gpt-sol", name="Sol", chosen=False, shares=[], limits=[])])
        )
        self.listing("gpt-luna", "gpt-new", work="gpt-sol")
        catalog.command(str(self.config))
        self.assertEqual(self.ranked(), ["gpt-luna"])
        self.assertEqual([one["model"] for one in catalog.read(self.dir)["models"]], ["gpt-luna", "gpt-new"])
        source = Source(str(self.config), self.dir, self.dir, self.dir)
        [(at, name, settings)] = json.loads(extra_models_left._left(source, 0))
        self.assertEqual((name, settings), ("gpt-sol", ["Build Model"]))
        catalog.command(str(self.config))
        self.assertEqual(json.loads(extra_models_left._left(source, 0))[0][0], at)

    def test_a_model_that_is_offered_again_is_only_imported(self):
        self.listing("gpt-luna", "gpt-sol")
        catalog.command(str(self.config))
        self.listing("gpt-luna")
        catalog.command(str(self.config))
        self.listing("gpt-luna", "gpt-sol", ranking=["gpt-luna"])
        catalog.command(str(self.config))
        self.assertEqual((self.ranked(), self.left()), (["gpt-luna"], []))

    def test_an_agents_run_writes_no_settings(self):
        self.listing("gpt-luna", "gpt-sol")
        catalog.command(str(self.config))
        self.listing("gpt-luna")
        with mock.patch.dict(os.environ, {FACTORY_RUN: "1"}):
            catalog.command(str(self.config))
        self.assertEqual((self.ranked(), self.left()), (["gpt-luna", "gpt-sol"], ["gpt-sol"]))

    def test_a_failed_or_empty_look_removes_nothing(self):
        for broken in ("#!/bin/sh\nexit 3\n", "#!/bin/sh\necho '{\"models\": []}'\n"):
            with self.subTest(broken=broken):
                self.listing("gpt-luna", "gpt-sol")
                catalog.command(str(self.config))
                self.program("codex", broken)
                with self.config.open("a") as file:
                    file.write('[agent.choose]\nranking = ["gpt-luna", "gpt-sol"]\n')
                catalog.tend(str(self.config), time.time() + 100_000)
                self.assertEqual((self.ranked(), self.left()), (["gpt-luna", "gpt-sol"], []))
                self.assertEqual(len(catalog.read(self.dir)["models"]), 2)

    def test_one_failed_list_keeps_what_another_list_dropped(self):
        self.listing("gpt-luna", "gpt-sol")
        catalog.command(str(self.config))
        self.listing("gpt-luna")
        os.environ[catalog.KEY] = "k"
        with mock.patch.object(catalog, "from_api", side_effect=OSError):
            catalog.command(str(self.config))
        self.assertEqual((self.ranked(), self.left()), (["gpt-luna", "gpt-sol"], []))
        self.assertIn("gpt-sol", [one["model"] for one in catalog.kept(self.dir)["models"]])

    def test_with_nobody_to_ask_the_import_says_so(self):
        self.config.write_text(f'[supervisor]\nstate_dir = "{self.dir}"\n[agent]\nfirst = ["my-agent"]\n')
        self.assertFalse(catalog.tend(str(self.config), 1_000_000))
        with self.assertRaisesRegex(SystemExit, "nobody can be asked"):
            catalog.command(str(self.config))

    def test_models_only_the_limits_name_are_listed_too(self):
        one = Model(model="gpt-luna", name="Luna", chosen=False, shares=[], limits=[])
        write_limits(self.dir, Limits(at=1, models=[one]))
        self.assertEqual(
            catalog.read(self.dir)["models"], [{"model": "gpt-luna", "name": "Luna", "source": catalog.PROVIDER}]
        )

    def test_the_suggested_ranking_puts_the_better_line_and_the_newer_model_first(self):
        names = ["gpt-luna", "claude-haiku-5-5", "claude-opus-5-5", "claude-opus-5-6", "claude-fable-5-2"]
        listed = [catalog.Offered(model=name, name=name, source="x") for name in names]
        self.assertEqual(
            catalog.suggested(listed),
            ["claude-fable-5-2", "claude-opus-5-6", "claude-opus-5-5", "claude-haiku-5-5", "gpt-luna"],
        )


if __name__ == "__main__":
    unittest.main()
