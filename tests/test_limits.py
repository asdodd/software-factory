"""Models and their limits: asked of a provider's command or Anthropic's API, and shown on the Model Usage page."""

import io
import json
import os
import re
import tempfile
import time
import tomllib
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from html import escape
from pathlib import Path
from unittest import mock

from factory import board, board_sim, check, limits, store, subscription
from factory.board_views import amount, bars, left_of, models_html
from factory.tracker import ServiceError
from tests.test_trackers import FakeService


def group(models, **values):
    return {
        "type": "rate_limit",
        "group": {"type": "model_group"},
        "models": models,
        "limits": [{"type": name, "value": value} for name, value in values.items()],
    }


class CommandTest(unittest.TestCase):
    def ask(self, *models, **settings):
        return limits.ask({"command": ["echo", json.dumps(models)], **settings})

    def test_a_model_can_be_limited_by_requests_or_by_tokens(self):
        (by_requests,) = self.ask({"model": "a", "left": 212, "limit": 300})
        (by_tokens,) = self.ask({
            "model": "b",
            "limits": [
                {"unit": "input tokens", "left": 9, "limit": 10, "per": "minute"},
                {"unit": "tokens", "limit": 5000},
            ],
        })
        self.assertEqual(by_requests["limits"], [{"unit": "requests", "per": "", "limit": 300, "left": 212}])
        self.assertEqual(
            by_tokens["limits"],
            [
                {"unit": "input tokens", "per": "minute", "limit": 10, "left": 9},
                {"unit": "tokens", "per": "", "limit": 5000, "left": None},
            ],
        )

    def test_every_model_is_kept_with_the_chosen_ones_first(self):
        given = [{"model": name, "limits": []} for name in "abc"]
        found = self.ask(*given, models={"c": "Model C", "b": "Model B"})
        self.assertEqual(
            [(m["name"], m["chosen"]) for m in found], [("Model C", True), ("Model B", True), ("a", False)]
        )

    def test_only_one_kind_of_limit_is_kept(self):
        both = {"model": "a", "limits": [{"unit": unit, "limit": 9} for unit in ("requests", "input tokens")]}
        only = {"model": "b", "left": 1, "limit": 9}
        for by, models, units in (
            ("auto", [both, only], [["input tokens"], []]),
            ("auto", [only], [["requests"]]),
            ("requests", [both, only], [["requests"], ["requests"]]),
            ("tokens", [both, only], [["input tokens"], []]),
        ):
            with self.subTest(by, models=models):
                self.assertEqual([[one["unit"] for one in m["limits"]] for m in self.ask(*models, by=by)], units)
        with self.assertRaisesRegex(ValueError, "by is token, not one of auto, requests, tokens, subscription"):
            self.ask(both, by="token")

    def test_who_to_ask_is_worked_out(self):
        with self.assertRaisesRegex(ValueError, "kind is openai, not one of command, anthropic"):
            limits.ask({"kind": "openai"})
        for settings, key, who in (
            ({}, "", ""),
            ({"command": []}, "", ""),
            ({"command": []}, "k", "anthropic"),
            ({"command": ["x"], "by": "subscription"}, "k", ""),
            ({"command": ["x"]}, "k", "command"),
            ({"kind": "anthropic"}, "", "anthropic"),
            ({"kind": "command", "command": []}, "k", ""),
        ):
            with self.subTest(settings, key=key), mock.patch.dict(os.environ, {"ANTHROPIC_ADMIN_KEY": key}):
                self.assertEqual(limits.source(settings), who)


class AnthropicTest(unittest.TestCase):
    def setUp(self):
        self.pages = {
            None: {
                "data": [group(["opus-5", "opus-6"], requests_per_minute=4000, input_tokens_per_minute=2_000_000)],
                "next_page": "two",
            },
            "two": {
                "data": [group(["haiku"], input_tokens_per_minute_cache_aware=7, fast_otpm=8, tokens_per_day=9)],
                "next_page": None,
            },
        }
        self.service = FakeService(
            {
                ("GET", "/v1/organizations/rate_limits"): lambda m, q, b: (
                    self.pages[q.get("page")] if q["group_type"] == "model_group" else None
                )
            },
            "x-api-key",
        )
        self.addCleanup(self.service.close)
        self.settings = {"kind": "anthropic", "url": self.service.url, "token_env": "TEST_KEY"}

    def test_every_model_is_read_with_its_requests_and_tokens(self):
        with mock.patch.dict(os.environ, {"TEST_KEY": "k"}):
            found = limits.Anthropic(self.settings).models()
        self.assertEqual(
            [(m["model"], m["shares"]) for m in found], [("opus-5", ["opus-6"]), ("opus-6", ["opus-5"]), ("haiku", [])]
        )
        self.assertEqual(
            [[(one["unit"], one["per"], one["limit"], one["left"]) for one in m["limits"]] for m in found[1:]],
            [
                [("requests", "minute", 4000, None), ("input tokens", "minute", 2_000_000, None)],
                [
                    ("input tokens (cache aware)", "minute", 7, None),
                    ("fast mode output tokens", "minute", 8, None),
                    ("tokens", "day", 9, None),
                ],
            ],
        )
        self.assertEqual({key for _, _, key in self.service.requests}, {"k"})

    def test_the_command_prints_them(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TEST_KEY": "k"}):
            config = Path(tmp) / "factory.toml"
            config.write_text(f'[limits]\ntoken_env = "TEST_KEY"\nurl = "{self.service.url}"\nby = "tokens"\n')
            with redirect_stdout(io.StringIO()) as out:
                limits.main(["--config", str(config)])
        self.assertEqual(
            out.getvalue().splitlines()[:2],
            ["opus-5: 2M input tokens per minute", "opus-6: 2M input tokens per minute"],
        )

    def test_a_missing_key_is_said_in_a_few_words(self):
        with self.assertRaises(ServiceError) as caught:
            limits.ask(self.settings)
        self.assertEqual(
            (caught.exception.short, caught.exception.service), ("Anthropic's token is missing", "Anthropic")
        )


class SubscriptionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "control"
        self.account = Path(self.tmp.name) / "account"
        patch = mock.patch.object(subscription, "CONTROL", self.account)
        patch.start()
        self.addCleanup(patch.stop)

    def told(self, now=100, **windows):
        subscription.keep(
            {name: {"used_percentage": used, "resets_at": resets} for name, (used, resets) in windows.items()},
            self.dir,
            now,
        )

    def left(self, now=100):
        found = subscription.read(self.dir, now)
        return {one["unit"]: one["left"] for one in found[0]["limits"]} if found else None

    def test_both_limits_are_kept_and_shown(self):
        self.assertIsNone(self.left())
        self.told(five_hour=(23.5, 5000), seven_day=(41, 90000))
        self.assertEqual(self.left(), {"5-hour limit": 76, "weekly limit": 59})
        (mine,) = subscription.read(self.dir, 100)
        self.assertEqual(
            [left_of(*one) for one in bars(mine)], ["76% of 5-hour limit left", "59% of weekly limit left"]
        )
        self.assertRegex(models_html([mine], 0, 820), r"Reported 12m ago.*76% left<p>Resets \w{3} \d\d:\d\d</p>")

    def test_only_the_last_report_is_shown_as_it_was_given(self):
        self.told(five_hour=(50, 5000), seven_day=(41, 90000))
        self.told(now=200, five_hour=(30, 5000))
        self.assertEqual((self.left(), subscription.read(self.dir, 300)[0]["at"]), ({"5-hour limit": 70}, 200))

    def test_a_window_that_has_started_again_is_left_out(self):
        self.told(five_hour=(50, 5000), seven_day=(41, 90000))
        self.assertEqual(self.left(now=6000), {"weekly limit": 59})
        self.assertEqual(self.left(now=90001), {})

    def test_it_says_why_there_is_nothing_to_show(self):
        def note(now=100):
            return subscription.read(self.dir, now, on=True)[0]["note"]

        self.assertIn("No limits reported yet", note())
        self.account.mkdir()
        store.usage_path(self.account).write_text("{")
        self.assertIn("can't be read", note())
        subscription.keep({"seven_day": {"used_percentage": 3, "resets_at": 90}}, self.account, 50)
        self.assertIn("started again", note())
        subscription.keep({}, self.account, 95)
        self.assertIn("reports no limits", note())

    def test_without_a_report_the_board_and_the_command_say_so(self):
        said = subscription.NO_REPORT
        (mine,) = subscription.read(self.dir, 100, on=True)
        self.assertEqual((mine["note"], mine["limits"]), (said, []))
        self.assertIn(escape(said), models_html([mine], 0, 100))
        config = Path(self.tmp.name) / "factory.toml"
        config.write_text(f'[supervisor]\nstate_dir = "{self.dir}"\n[limits]\nby = "subscription"\n')
        with redirect_stdout(io.StringIO()) as out:
            limits.main(["--config", str(config)])
        self.assertIn(f"Claude Subscription: {said}\n", out.getvalue())
        subscription.keep({"seven_day": {"used_percentage": 21, "resets_at": 9e12}}, self.dir, time.time() - 720)
        with redirect_stdout(io.StringIO()) as out:
            limits.main(["--config", str(config)])
        self.assertIn("Claude Subscription: 79% of weekly limit left (reported 12m ago)\n", out.getvalue())
        subscription.keep({}, self.dir, 1)
        src = board.Sources.from_config(config)
        store.write_limits(
            self.dir,
            store.Limits(
                at=99,
                models=[
                    store.Model(
                        model="m",
                        name="Old model",
                        chosen=True,
                        shares=[],
                        limits=[store.ModelLimit(unit="requests", per="", limit=9, left=1)],
                    )
                ],
            ),
        )
        above, said = board.top(src, 100), subscription.NO_BALANCE
        self.assertIn(f"<span>{escape(said)}</span></div>", board.as_fragment([], 100, False, above))
        self.assertIn(said, board.as_text([], 100, 120, above=above))
        self.assertNotIn("Reported", board.as_fragment([], 100, False, above))
        self.assertNotIn("Old model", board.as_fragment([], 100, False, above))
        self.told(seven_day=(41, 90000))
        by_requests = board.top(replace(src, subscribed=False), 100)
        self.assertEqual([m["name"] for m in by_requests.limits], ["Old model"])

    def test_a_factory_with_its_own_control_folder_shows_the_accounts_limits(self):
        subscription.keep({"seven_day": {"used_percentage": 3, "resets_at": 9e12}}, self.account, 50)
        self.assertEqual(subscription.read(self.dir, 100), [])
        config = Path(self.tmp.name) / "factory.toml"
        config.write_text(
            f'[supervisor]\nstate_dir = "{self.dir}"\ncontrol_dir = "{self.dir}"\n[limits]\nby = "subscription"\n'
        )
        above = board.top(board.Sources.from_config(config), 100)
        self.assertEqual([left_of(*one) for one in bars(above.limits[0])], ["97% of weekly limit left"])

    def test_the_status_line_never_fails(self):
        limits_now = {"five_hour": {"used_percentage": 24, "resets_at": 9e12}}
        for given, said in (
            (
                json.dumps({"model": {"display_name": "Opus"}, "rate_limits": limits_now}),
                "Opus  5-hour limit 76% left\n",
            ),
            ('{"model": {"display_name": "Opus"}}', "Opus  5-hour limit 76% left\n"),
            ("no JSON", "\n"),
            ("[]", "\n"),
            ('{"model": {"display_name": "Opus"}, "rate_limits": {"five_hour": 7}}', "Opus\n"),
        ):
            with (
                self.subTest(given),
                mock.patch.object(subscription, "CONTROL", self.dir),
                mock.patch("sys.stdin", io.StringIO(given)),
                redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(subscription.main(), 0)
                self.assertEqual(out.getvalue(), said)


class SimulatorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "factory.toml"
        for patch in (
            mock.patch.object(subscription, "CONTROL", self.dir),
            mock.patch.dict(os.environ, {"ANTHROPIC_ADMIN_KEY": ""}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_uses_the_real_limits_only_when_something_says_what_they_are(self):
        self.assertIsNone(board_sim.real_limits(self.config))
        with mock.patch.dict(os.environ, {"ANTHROPIC_ADMIN_KEY": "k"}):
            self.assertEqual(board_sim.real_limits(self.config), ({"every_minutes": 5}, self.dir))
        subscription.keep({"seven_day": {"used_percentage": 21, "resets_at": 9e12}}, self.dir, 5)
        self.assertEqual(board_sim.real_limits(self.config), ({"by": "subscription"}, self.dir))
        for text, found in (
            ("", None),
            ('by = "subscription"', {"by": "subscription"}),
            (
                'command = ["x"]\n[limits.models]\n"gpt-5.5" = "GPT"',
                {"every_minutes": 5, "command": ["x"], "models": {"gpt-5.5": "GPT"}},
            ),
        ):
            with self.subTest(text):
                self.config.write_text(f'[supervisor]\nstate_dir = "{self.dir}/state"\n[limits]\n{text}\n')
                real = board_sim.real_limits(self.config)
                self.assertEqual(real and real[0], found)
        written = tomllib.loads(board_sim.config_text(self.dir, 1, "pick", 5, real[0]))
        self.assertEqual(written["limits"], real[0])

    def test_agents_can_still_be_taken_down_and_brought_back(self):
        limits_now = board_sim.made_up_limits(self.dir, "requests")
        sim = board_sim.Simulation(self.dir, 0, 1, "http://x", "pick", 5, limits_now)
        for line, found in (("down agents", ["Agents can't start on this machine"]), ("up", [])):
            with self.subTest(line):
                sim.act(line)
                said = [one["text"] for one in check.find(sim.config) if not check.warning(one)]
                self.assertEqual(said, found)

    def test_real_reports_reach_its_board(self):
        subscription.keep({"seven_day": {"used_percentage": 21, "resets_at": 9e12}}, self.dir, 5)
        root = self.dir / "sim"
        root.mkdir()
        settings, reports = board_sim.real_limits(self.config)
        board_sim.Simulation(root, 0, 1, "http://x", "pick", 5, settings, reports).world(time.time())
        above = board.top(board.Sources.from_config(root / "factory.toml"), time.time())
        self.assertEqual([left_of(*one) for m in above.limits for one in bars(m)], ["79% of weekly limit left"])


class PageTest(unittest.TestCase):
    def page(self, *models):
        return models_html(list(models), 0, 0)

    def model(self, name, *found, shares=()):
        return {
            "model": name,
            "name": name,
            "chosen": False,
            "shares": list(shares),
            "limits": [{"unit": unit, "per": per, "limit": limit, "left": left} for unit, per, limit, left in found],
        }

    def test_there_is_a_column_for_each_thing_that_is_limited(self):
        by_requests = self.model("a", ("requests", "", 300, 212))
        by_tokens = self.model("b", ("input tokens", "minute", 2_000_000, None), shares=["c"])
        self.assertEqual(re.findall(r'<button type="button">(.*?)<', self.page(by_requests)), ["Model", "Requests"])
        html = self.page(by_requests, by_tokens)
        self.assertEqual(re.findall(r'<button type="button">(.*?)<', html), ["Model", "Requests", "Input Tokens"])
        self.assertRegex(
            html, r'<td data-sort="212"><meter max="300" .*value="212"></meter> 212 of 300</td><td data-sort="-1"></td>'
        )
        self.assertIn('<td data-sort="-1"></td><td data-sort="2000000">2M per minute</td>', html)
        self.assertIn("<p>Shares its limits with c</p>", html)

    def test_what_the_provider_says_is_escaped(self):
        self.assertNotIn("<i>", self.page(self.model("<i>", ("<i>", "<i>", 9, None), shares=["<i>"])))

    def test_amounts_are_short(self):
        self.assertEqual(
            [amount(n) for n in (0, 300, 4000, 10_000, 412_500, 1_250_000, 10_000_000)],
            ["0", "300", "4,000", "10K", "412.5K", "1.2M", "10M"],
        )


if __name__ == "__main__":
    unittest.main()
