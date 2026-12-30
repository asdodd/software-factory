"""The board, built from the files the supervisor and the agents write."""

import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from html import escape
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import board, check, inbox, sign_in
from factory.driver import hold_awake
from factory.store import Finished, computer, log_event, update_record, write_finished, write_record
from factory.turns import take

KIT = Path(__file__).parent.parent
NOW = 1_800_000_000.0


def model(key, name, *limits, chosen=True):
    return {
        "model": key,
        "name": name,
        "chosen": chosen,
        "shares": [],
        "limits": [{"unit": unit, "per": "minute", "limit": limit, "left": left} for unit, limit, left in limits],
    }


class BoardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state = self.dir / "state"
        self.src = board.Sources(self.state, self.state, self.dir / "tickets", 900, 3, 5, 2)

    def tearDown(self):
        self.tmp.cleanup()

    def track(self, key, state="Stage: build (pass)\nNext: test\nWaiting on: nothing\n", **record):
        base = {"key": key, "repos": ["portal"], "started": NOW - 7200, "heartbeat": NOW}
        write_record(self.state, key, {**base, **record})
        if state is not None:
            path = self.dir / "tickets" / key / "STATE.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(state)

    def card(self, key):
        return next(c for c in board.cards(self.src, NOW) if c.key == key)

    def column(self, key):
        return self.card(key).column

    def config(self):
        path = self.dir / "factory.toml"
        path.write_text(
            f'[supervisor]\nstate_dir = "{self.state}"\n[agent]\ntickets_dir = "{self.dir / "tickets"}"\n'
            '[tickets]\nkind = "jira"\n[code]\nkind = "gitlab"\n'
        )
        return str(path)


class PlacementTest(BoardCase):
    def test_the_factorys_tickets_land_in_the_column_that_says_what_happens_next(self):
        review = {"waiting": "MR review", "mrs": "open"}
        for name, record, column in (
            ("asleep", {}, board.IDLE),
            ("asks", {"waiting": "plan approval"}, board.NEEDS),
            ("ci running", {**review, "ci": "running"}, board.REVIEW),
            ("ready to merge", {**review, "ci": "passed"}, board.NEEDS),
            ("gave up", {"failures": 5, "last_error": "exit code 3"}, board.IDLE),
            ("retrying", {"failures": 1, "last_error": "rate limited", "retry_at": NOW + 600}, board.IDLE),
            ("dead", {"heartbeat": NOW - 9000, "restarts": 3}, board.IDLE),
        ):
            with self.subTest(name):
                self.track("A-1", **record)
                self.assertEqual(self.column("A-1"), column)

    def test_what_needs_a_person_says_which_kind_of_help(self):
        review, mine = {"waiting": "MR review", "mrs": "open"}, {"driver": "person", "heartbeat": NOW - 9000}
        for record, kind in (
            ({"waiting": "plan approval"}, board.ANSWER),
            ({**review, "ci": "passed"}, board.MERGE),
            ({**review, "ci": "canceled"}, board.STUCK),
            ({**review, "ci": "stuck"}, board.STUCK),
            ({**review, "mrs": "merged"}, board.WRAP_UP),
            ({**review, "mrs": "closed"}, board.ANSWER),
            ({**mine, "ci": "failed"}, board.STUCK),
            ({**mine, "conflict": True}, board.STUCK),
        ):
            with self.subTest(record=record):
                self.track("A-1", **record)
                card = self.card("A-1")
                self.assertEqual((card.column, card.kind), (board.NEEDS, kind))
                self.assertIn(f'data-kind="{kind}"', board.as_fragment([card], NOW, False))

    def test_every_other_card_is_one_of_its_columns_kinds_too(self):
        review = {"waiting": "MR review", "mrs": "open"}
        (self.state / "watch").mkdir(parents=True)
        for record, queued, kind in (
            ({**review, "ci": "running"}, False, board.CI_RUNNING),
            ({**review, "ci": "running"}, True, board.CI_QUEUE),
            ({**review, "ci": "unknown"}, False, board.CI_CHECK),
            ({**review, "ci": "passed", "conflict": True}, False, board.NEXT),
            ({"driver": "person"}, False, board.YOURS),
            ({"driver": "person", "heartbeat": NOW - 9000}, False, board.YOURS),
            ({"failures": 5, "last_error": "exit code 3"}, False, board.BROKE),
            ({"failures": 1, "last_error": "rate limited", "retry_at": NOW + 60}, False, board.RETRY),
            ({}, False, board.ASLEEP),
        ):
            with self.subTest(record=record, queued=queued):
                (self.state / "watch" / "A-1.json").write_text(
                    json.dumps({"mrs": {"portal MR 7": {"state": "open", "ci": record.get("ci"), "queued": queued}}})
                )
                self.track("A-1", **record)
                card = self.card("A-1")
                self.assertEqual(card.kind, kind)
                self.assertIn(kind, board.KEYS[card.column])
        for role, kind in (("work", board.BUILDING), ("review", board.REVIEWING)):
            with self.subTest(role), hold_awake(self.state, "A-1", role):
                self.assertEqual(self.card("A-1").kind, kind)

    def test_a_ticket_in_line_says_what_for_and_who_is_ahead(self):
        self.track("A-1", waiting="MR review", mrs="open", ci="passed")
        self.track("A-2")
        inbox.enqueue(self.state, "A-1", "findings", "x")
        inbox.enqueue(self.state, "A-1", "comment", "x")
        inbox.enqueue(self.state, "A-2", "start", "x")
        for key in ("A-1", "A-2"):
            update_record(self.state, key, lambda r: r.update(queued=NOW))
        self.track("A-3")
        with hold_awake(self.state, "A-3", "work"):
            first, second = self.card("A-1"), self.card("A-2")
        self.assertEqual(
            (first.kind, first.note),
            (
                board.NEXT,
                (
                    "Waiting for a free agent to handle the review's "
                    "findings, answer 1 message: number 1 in line; A-3 is running"
                ),
            ),
        )
        self.assertEqual(second.note, "Waiting for a free agent to start the ticket: number 2 in line; A-3 is running")

    def test_an_mr_is_not_shown_as_passed_while_that_may_be_out_of_date(self):
        (self.state / "watch").mkdir(parents=True)
        seen = {"state": "open", "ci": "passed", "conflict": True}
        for ci, checking, shown in (
            ("passed", False, "open, CI passed, conflict"),
            ("passed", True, "open, CI passed, checking for conflicts"),
            ("unknown", False, "open, checking CI and conflicts"),
        ):
            with self.subTest(shown):
                self.track("A-1", waiting="MR review", mrs="open", ci=ci)
                (self.state / "watch" / "A-1.json").write_text(
                    json.dumps({"mrs": {"portal MR 7": {**seen, "checking": checking}}})
                )
                self.assertEqual([item.text for item in self.card("A-1").repos["portal"]], [f"MR 7 ({shown})"])

    def test_a_fix_nobody_reviewed_is_said_on_the_card(self):
        for ci in ("passed", "running"):
            self.track("A-1", waiting="MR review", mrs="open", ci=ci, last_wake=NOW, unreviewed=True)
            note = self.card("A-1").note
            self.assertEqual(note.count("Fixed after the review, not reviewed again"), 1, note)
            self.assertNotEqual(self.card("A-1").kind, board.MERGE)

    def test_every_mr_and_every_branch_without_one_is_listed(self):
        self.track("A-1", waiting="MR review", mrs="open", ci="running")
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text(
            json.dumps({
                "mrs": {
                    "portal MR 7": {"state": "merged", "ci": "passed", "url": "https://x/7"},
                    "search MR 8": {"state": "open", "ci": "running", "queued": True, "url": "https://x/8"},
                    "billing MR 9": {"state": "open", "ci": "failed", "conflict": True, "url": "https://x/9"},
                },
                "branches": {"acme ai/A-1": "https://x/acme"},
                "unopened": {"acme ai/A-1": {"conflict": True, "next_conflict": 0}},
            })
        )
        card = self.card("A-1")
        self.assertEqual(
            {repo: [(item.text, item.url) for item in items] for repo, items in card.repos.items()},
            {
                "search": [("MR 8 (open, CI in queue)", "https://x/8")],
                "billing": [("MR 9 (open, CI failed, conflict)", "https://x/9")],
                "portal": [("MR 7 (merged)", "https://x/7")],
                "acme": [("ai/A-1 (no MR yet, conflict)", "https://x/acme")],
            },
        )
        self.assertEqual(
            re.findall(r'href="(.*?)"', board.as_fragment([card], NOW, False)),
            ["https://x/8", "https://x/9", "https://x/7", "https://x/acme"],
        )
        self.assertIn(
            "      MRs:\n        search\n          MR 8 (open, CI in queue)\n", board.as_text([card], NOW, 200)
        )
        self.assertIn("        acme\n          ai/A-1 (no MR yet, conflict)", board.as_text([card], NOW, 200))

    def test_a_repo_with_no_mr_or_branch_yet_is_listed_by_name(self):
        self.track("A-1", repos=["portal", "billing"])
        card = self.card("A-1")
        self.assertEqual(card.repos, {"portal": [], "billing": []})
        self.assertIn(
            '<dt>MRs</dt><dd><div class="repo">portal</div><div class="repo">billing</div></dd>',
            board.as_fragment([card], NOW, False),
        )

    def test_the_stages_row_says_what_is_done_what_is_on_and_what_is_next(self):
        log = "\n## Log\n\n- 2026-01-01 pull, ready, triage (m): easy.\n- 2026-01-02 test (m): failed, twice\n"
        for stage, following, row in (
            ("build (pass)", "test", "Done: pull, ready, triage, build; Next: test"),
            ("respond (pass)", "respond", "Done: pull, ready, triage; Next: respond"),
            ("test (fail)", "build", "Done: pull, ready, triage; Now: test (failed); Next: build"),
            ("ready (waiting)", "ready", "Done: pull, triage; Now: ready (waiting)"),
            ("build (running)", "test", "Done: pull, ready, triage; Now: build; Next: test"),
        ):
            with self.subTest(stage):
                self.track("A-1", f"Stage: {stage}\nNext: {following}\n{log}")
                self.assertEqual(dict(self.card("A-1").facts)["Stages"], row)
        self.track("A-1", None)
        (self.dir / "tickets" / "A-1" / "STATE.md").write_text("Attempts: 0/2\n")
        self.assertEqual(self.card("A-1").facts, [])

    def test_the_stage_an_agent_is_on_shows_while_it_runs(self):
        for role, stage, following, row in (
            ("work", "design (pass)", "build", "Done: design; Now: build; Next: test"),
            ("work", "publish (pass)", "review", "Done: publish; Now: respond"),
            ("work", "respond (pass)", "respond", "Now: respond"),
            ("work", "maintain (pass)", "done", "Done: maintain; Next: done"),
            ("review", "publish (pass)", "review", "Done: publish; Now: review; Next: respond"),
        ):
            with self.subTest(role=role, stage=stage):
                self.track("A-1", f"Stage: {stage}\nNext: {following}\n")
                with hold_awake(self.state, "A-1", role):
                    self.assertEqual(dict(self.card("A-1").facts)["Stages"], row)
        self.track("A-1", "Stage: test (fail)\nNext: build\n")
        for role in ("work", "review"):
            with self.subTest(role), hold_awake(self.state, "A-1", role):
                self.assertEqual(dict(self.card("A-1").facts)["Stages"], "Now: test (failed); Next: build")

    def test_a_ticket_with_only_a_branch_does_not_claim_to_have_an_mr(self):
        self.track("A-1", waiting="MR review")
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text('{"mrs": {}, "branches": {"acme ai/A-1": ""}}')
        card = self.card("A-1")
        self.assertEqual(
            (card.column, card.kind, card.note), (board.NEEDS, board.WRAP_UP, "The branch is pushed and has no MR yet")
        )

    def test_failed_tickets_come_first_among_those_not_running(self):
        self.track("A-1", started=NOW - 9000)
        self.track("A-2", started=NOW, failures=5, last_error="exit code 3")
        self.assertEqual(
            [(c.key, c.column) for c in board.cards(self.src, NOW)], [("A-2", board.IDLE), ("A-1", board.IDLE)]
        )

    def test_a_clean_up_comes_after_a_ticket_that_needs_an_answer(self):
        write_finished(
            self.state,
            Finished(
                key="A-1",
                at=NOW - 9000,
                reason="merged and closed",
                url="",
                title="",
                priority="",
                rank=0,
                repos=[],
                branch="ai/A-1",
                mrs={},
            ),
        )
        self.track("A-2", waiting="your answer")
        self.assertEqual(
            [(c.key, c.column) for c in board.cards(self.src, NOW)], [("A-2", board.NEEDS), ("A-1", board.NEEDS)]
        )

    def test_a_quiet_conversation_looks_the_same_as_a_busy_one(self):
        for spent in (60, 2400):
            with self.subTest(spent):
                self.track("A-1", driver="person", heartbeat=NOW - spent)
                card = self.card("A-1")
                self.assertEqual((card.column, card.kind), (board.NEEDS, board.YOURS))
                self.assertEqual(card.note, "in your conversation")

    def test_a_closed_ticket_is_a_cleanup_task_that_lists_what_is_left(self):
        (self.state / "cleanup").mkdir(parents=True)
        (self.state / "cleanup" / "A-1.json").write_text(
            json.dumps({
                "at": NOW,
                "reason": "merged and closed",
                "repos": ["portal", "search", "acme"],
                "branch": "ai/A-1",
                "url": "https://x/A-1",
                "mrs": {"portal MR 7": "https://x/7", "search MR 8": "https://x/8"},
            })
        )
        (self.src.tickets.parent / "worktrees" / "A-1" / "portal").mkdir(parents=True)
        (self.src.tickets / "A-1").mkdir(parents=True)
        (self.src.tickets / "A-1" / "CLEANUP.md").write_text(
            "# Clean up\n\n- Turn off <b>old_login</b> in staging.\n- [ ] Ask Ann about the copy.\nNot a point.\n"
        )
        card = self.card("A-1")
        self.assertEqual(
            [text for text, _ in card.links["To do"]],
            ["Turn off <b>old_login</b> in staging.", "Ask Ann about the copy."],
        )
        self.assertIn("Turn off &lt;b&gt;old_login&lt;/b&gt; in staging.", board.as_fragment([card], NOW, False))
        self.assertEqual((card.column, card.kind, card.calls), (board.NEEDS, board.CLEAN_UP, ("cleanup", "cleaned")))
        self.assertEqual(card.note, "Merged and closed. Clean up what it left behind")
        self.assertEqual(
            [text for text, _ in card.links["Clean up"]],
            [
                "branch ai/A-1 in portal",
                "branch ai/A-1 in search",
                f"On {computer()}:",
                f"{self.src.tickets.parent}/worktrees/A-1/portal",
                f"{self.src.tickets}/A-1",
            ],
        )
        self.track("A-1")
        self.assertEqual(self.card("A-1").kind, board.ASLEEP)

    def test_a_clean_up_card_with_nothing_to_do_offers_only_clean_up(self):
        (self.state / "cleanup").mkdir(parents=True)
        task = {"at": NOW, "reason": "closed", "mrs": {}, "todo": []}
        (self.state / "cleanup" / "A-1.json").write_text(json.dumps(task))
        self.assertEqual(self.card("A-1").calls, ("cleanup",))

    def test_after_clean_up_the_card_shows_what_was_kept_and_the_points(self):
        (self.state / "cleanup").mkdir(parents=True)
        kept = [
            {"what": "/w/worktrees/A-1/portal", "computer": "mac", "why": "it has a stash"},
            {"what": "branch ai/A-1 in portal", "computer": "", "why": "it has an open MR"},
        ]
        task = {"at": NOW, "reason": "closed", "mrs": {}, "kept": kept, "todo": ["Turn the flag off."]}
        task["clones"] = {"elsewhere": "/srv/kit"}
        (self.state / "cleanup" / "A-1.json").write_text(json.dumps(task))
        card = self.card("A-1")
        self.assertEqual(card.links["Clean up"], [])
        self.assertEqual(
            [text for text, _ in card.links["Kept"]],
            [
                "branch ai/A-1 in portal\nit has an open MR",
                "On mac:",
                "/w/worktrees/A-1/portal\nit has a stash",
            ],
        )
        self.assertEqual([name for name, _ in card.facts], ["To do", "Kept"])
        self.assertIn("Closed. Clean Up kept some of what it left behind", card.note)
        self.assertIn(
            "<div>/w/worktrees/A-1/portal<span class=why>it has a stash</span></div>",
            board.as_fragment([card], NOW, False),
        )
        self.assertEqual([text for text, _ in card.links["To do"]], ["Turn the flag off."])
        self.assertIn("clones on elsewhere", card.note)

    def test_a_repo_that_cannot_be_tracked_is_named_on_the_card(self):
        self.track("A-1", untracked=["kitchen"])
        [card] = board.cards(self.src, NOW)
        self.assertIn("No address for kitchen", card.problem)
        self.track("A-1", untracked=[])
        self.assertEqual(board.cards(self.src, NOW)[0].problem, "")

    def test_the_title_goes_with_the_key_but_only_where_a_person_reads_it(self):
        self.track("A-1")
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text(json.dumps({"title": "Fix <b>the</b> login " + "x" * 90}))
        shown = board.cards(self.src, NOW, self.state / "no-logs")
        self.assertIn("<h3>A-1: Fix &lt;b&gt;the&lt;/b&gt; login x", board.as_fragment(shown, NOW, False))
        [head] = [line for line in board.as_text(shown, NOW, 70).splitlines() if "A-1" in line]
        self.assertRegex(head, r"^  A-1: Fix <b>the</b> login x+…  \[factory\]  \S+$")
        self.assertEqual(len(head), 70)
        self.assertNotIn("Fix", board.as_html(board.cards(self.src, NOW), NOW, 5))

    def test_a_clicked_card_lists_every_ci_job_in_progress_only_where_a_person_reads_it(self):
        def mr(state, *jobs):
            keys = ("job", "at", "of", "step")
            return {"state": state, "ci": "running", "progress": [dict(zip(keys, job, strict=True)) for job in jobs]}

        self.track("A-1", waiting="MR review", mrs="open", ci="running")
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text(
            json.dumps({
                "mrs": {
                    "portal MR 1": mr("open", ("test", 4, 9, "Run <tests>"), ("docs", 0, 0, "")),
                    "search MR 2": mr("open", ("unit", 2, 5, "")),
                    "billing MR 3": mr("merged", ("old", 1, 1, "")),
                }
            })
        )
        lines = ["test: Run <tests>, step 4 of 9", "docs", "unit: job 2 of 5"]
        [card] = board.cards(self.src, NOW, self.state / "no-logs")
        self.assertEqual([job for items in card.repos.values() for item in items for job in item.progress], lines)
        page = board.as_fragment([card], NOW, False)
        self.assertIn(
            "MR 1 (open, CI running)<ul><li>test: Run &lt;tests&gt;, step 4 of 9</li><li>docs</li></ul>", page
        )
        self.assertIn(
            "MR 1 (open, CI running)\n            test: Run <tests>, step 4 of 9", board.as_text([card], NOW, 400)
        )
        self.assertNotIn("Run <tests>", board.as_text(board.cards(self.src, NOW), NOW, 200))
        for record in ({"ci": "unknown"}, {"ci": "running", "stopped": "released"}):
            with self.subTest(record):
                self.track("A-1", **record)
                [card] = board.cards(self.src, NOW, self.state / "no-logs")
                self.assertFalse([item for items in card.repos.values() for item in items if item.progress])

    def test_a_ticket_that_closes_while_the_board_reads_it_does_not_vanish(self):
        self.track("A-1")
        (self.state / "cleanup").mkdir()
        (self.state / "cleanup" / "A-1.json").write_text(
            json.dumps(
                {"at": NOW, "reason": "merged and closed", "repos": [], "branch": "ai/A-1", "url": "", "mrs": {}}
            )
        )
        with mock.patch.object(board, "read_record", return_value={}):
            self.assertEqual([c.kind for c in board.cards(self.src, NOW)], [board.CLEAN_UP])

    def test_a_ticket_that_is_retired_while_the_board_is_drawn_keeps_a_card(self):
        self.track("A-1")

        def retire_first(state, key):
            (state / "cleanup").mkdir(exist_ok=True)
            (state / "cleanup" / f"{key}.json").write_text(
                json.dumps(
                    {"at": NOW, "reason": "merged and closed", "repos": [], "branch": "ai/A-1", "url": "", "mrs": {}}
                )
            )
            return {}

        with mock.patch.object(board, "read_record", side_effect=retire_first):
            self.assertEqual([c.kind for c in board.cards(self.src, NOW)], [board.CLEAN_UP])

    def test_a_conflict_goes_back_to_the_agent_while_ci_still_runs(self):
        self.track("A-1", waiting="MR review", mrs="open", ci="running", conflict=True)
        self.assertEqual(self.card("A-1").kind, board.CI_RUNNING)
        inbox.enqueue(self.state, "A-1", "conflict", "portal MR 7 conflicts with its target branch. Resolve it.")
        card = self.card("A-1")
        self.assertEqual((card.column, card.kind), (board.IDLE, board.NEXT))
        self.assertEqual(card.note, "The agent goes on shortly: 1 new event")

    def test_findings_that_wait_for_ci_are_not_next_in_line(self):
        for ci, kind in (("running", board.CI_RUNNING), ("unknown", board.CI_CHECK), ("passed", board.NEXT)):
            with self.subTest(ci):
                self.track("A-1", mrs="open", ci=ci)
                inbox.drop(self.state, "A-1")
                inbox.enqueue(self.state, "A-1", "findings", "x")
                card = self.card("A-1")
                self.assertEqual(card.kind, kind)
                self.assertIn("handle the review's findings", card.note)
        inbox.enqueue(self.state, "A-1", "user", "Go on.")
        self.track("A-1", mrs="open", ci="running")
        self.assertEqual(self.card("A-1").column, board.IDLE)

    def test_an_agent_that_waits_on_an_mr_nobody_can_find_says_so(self):
        self.track("A-1", waiting="MR review")
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text(json.dumps({"polled": NOW, "mrs": {}, "branches": {}}))
        card = self.card("A-1")
        self.assertEqual((card.column, card.kind), (board.NEEDS, board.WRAP_UP))
        self.assertIn("no MR or branch of it was found", card.note)

    def test_a_conflict_that_waits_for_another_mr_says_so(self):
        self.track("A-1", waiting="MR review", mrs="open", ci="passed", conflict=True)
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text(
            json.dumps(
                {"mrs": {"portal MR 7": {"state": "open", "ci": "passed", "conflict": True, "behind": "portal MR 5"}}}
            )
        )
        card = self.card("A-1")
        self.assertEqual((card.column, card.kind), (board.IDLE, board.NEXT))
        self.assertIn("once portal MR 5 is merged", card.note)

    def test_the_trackers_status_is_in_the_details(self):
        self.track("A-1")
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text('{"title": "Fix it", "status": "In <Review>"}')
        shown = board.cards(self.src, NOW, self.state / "no-logs")
        self.assertIn("<dt>Status</dt><dd>In &lt;Review&gt;</dd><dt>Stages</dt>", board.as_fragment(shown, NOW, False))
        self.assertIn("Status: In <Review>", board.as_text(shown, NOW, 120))
        self.assertNotIn("Review", board.as_html(board.cards(self.src, NOW), NOW, 5))

    def test_a_column_starts_with_the_most_urgent_ticket_and_what_can_not_be_read(self):
        (self.state / "watch").mkdir(parents=True)
        for key, rank in (("A-1", 3), ("A-2", 0), ("A-3", None), ("A-4", 0)):
            self.track(key, started=NOW - 100 * int(key[-1]))
            if rank is not None:
                (self.state / "watch" / f"{key}.json").write_text(json.dumps({"rank": rank}))
        (self.state / "sessions" / "A-5.json").write_text("{ half")
        self.assertEqual([c.key for c in board.cards(self.src, NOW)], ["A-5", "A-4", "A-2", "A-1", "A-3"])

    def test_the_count_leaves_out_a_persons_conversations_and_says_when_it_is_full(self):
        self.track("A-1", halted=True)
        self.track("A-2", driver="person")
        self.assertIn(
            '<p class="held" data-full="" data-held="1" data-max="2">1 of 2 claimed</p>',
            board.as_fragment([], NOW, False, board.top(self.src, NOW)),
        )
        (self.state / "sessions" / "A-3.json").write_text("{ half")
        self.assertIn(
            '<p class="held" data-full="yes" data-held="2" data-max="2">2 of 2 claimed, so finish one first</p>',
            board.as_fragment([], NOW, False, board.top(self.src, NOW)),
        )

    def test_the_agents_working_are_counted_beside_the_most_there_can_be(self):
        src = replace(self.src, max_agents=3)
        self.track("A-1")
        with take(self.state, "A-1", "sonnet", 3, 0):
            self.assertIn(
                '<p class="working" data-now="1" data-max="3">1 of 3 agents working</p>',
                board.as_fragment([], NOW, False, board.top(src, NOW)),
            )
        self.assertIn("0 of 3 agents working", board.as_text([], NOW, 120, above=board.top(src, NOW)))

    def test_up_next_and_the_limits_are_above_the_columns(self):
        self.track("A-1")
        (self.state / "up-next.json").write_text(
            json.dumps({
                "auto": False,
                "tickets": [
                    {"key": "A-1", "title": "Claimed since", "priority": "High"},
                    {"key": "A-2", "title": "Fix <b>it</b>", "priority": "Low", "waits_for": ["A-1"]},
                ],
            })
        )
        (self.state / "limits.json").write_text(
            json.dumps({
                "at": NOW - 720,
                "models": [
                    model("opus-id", "Opus 5.5", ("requests", 300, 212)),
                    model("haiku-id", "Haiku", ("requests", 4000, 3900), ("input tokens", 2_000_000, 1_250_000)),
                    model("fable-id", "Fable", ("input tokens", 500_000, None)),
                    model("other-id", "other-id", ("requests", 9, 1), chosen=False),
                ],
            })
        )
        above = board.top(self.src, NOW, titled=True)
        page, text = board.as_fragment([], NOW, False, above), board.as_text([], NOW, 120, above=above)
        self.assertRegex(
            page, r'<label title="opus-id">Opus 5.5 <meter max="300" .*value="212"></meter> 212 of 300 requests left<'
        )
        self.assertIn('value="1250000"></meter> 1.2M of 2M input tokens left<', page)
        self.assertIn("<span>Reported 12m ago</span>", page)
        self.assertNotRegex(page, "Fable|other-id")
        self.assertIn(
            "Opus 5.5: 212 of 300 requests left  "
            "Haiku: 1.2M of 2M input tokens left  Reported 12m ago\n1 of 2 claimed\n0 of 1 agents working\n\n"
            "UP NEXT (1)\n  A-2 - Low - Fix <b>it</b> - waits for A-1\n",
            text,
        )
        self.assertNotIn("Fix", board.as_text([], NOW, 120, above=board.top(self.src, NOW)))

    def test_each_column_explains_its_colors(self):
        html = board.as_fragment([], NOW, False)
        for section, column in zip(html.split("<section")[1:], board.COLUMNS, strict=True):
            self.assertEqual(re.findall(r'<span data-kind="([\w-]+)">', section), list(board.KEYS[column]))

    def test_an_awake_agent_is_working_until_its_process_goes(self):
        self.track("A-1")
        with hold_awake(self.state, "A-1", "review"):
            self.assertEqual(self.column("A-1"), board.WORKING)
            self.assertIn("review agent", self.card("A-1").note)
        self.assertEqual(self.column("A-1"), board.IDLE)
        code = (
            "import os, sys; from factory.driver import hold_awake\n"
            "with hold_awake(sys.argv[1], 'A-1', 'work'): os._exit(9)"
        )
        subprocess.run([sys.executable, "-B", "-c", code, str(self.state)], cwd=KIT)
        self.assertEqual(self.column("A-1"), board.IDLE)

    def test_a_persons_work_is_marked_as_theirs(self):
        old = NOW - 9000
        for name, record, state, column in (
            ("typing", {}, "nothing", board.NEEDS),
            ("idle", {"heartbeat": old}, "nothing", board.NEEDS),
            ("asks", {"heartbeat": old}, "plan approval", board.NEEDS),
            ("in review", {"heartbeat": old}, "MR review", board.IDLE),
            ("in review while CI runs", {"heartbeat": old, "ci": "running"}, "MR review", board.REVIEW),
            ("broken CI", {"heartbeat": old, "ci": "failed"}, "MR review", board.NEEDS),
        ):
            with self.subTest(name):
                self.track("DRAFT-login", f"Stage: x (pass)\nWaiting on: {state}\n", driver="person", **record)
                card = self.card("DRAFT-login")
                self.assertEqual((card.column, card.driver), (column, "you"))
        inbox.enqueue(self.state, "DRAFT-login", "pipeline", "CI failed")
        self.track("DRAFT-login", driver="person", heartbeat=old)
        self.assertEqual(self.column("DRAFT-login"), board.NEEDS)
        self.assertIn("DRAFT-login (no ticket yet)  [you]", board.as_text(board.cards(self.src, NOW), NOW, 200))

    def test_a_card_takes_messages_only_when_an_agent_can_get_them(self):
        self.track("A-1")
        self.track("A-2", driver="person")
        self.track("A-3")
        (self.state / "sessions" / "A-3.json").write_text("{")
        for key, closed_to in (("A-1", ""), ("A-2", "Say it in your conversation"), ("A-3", "Its files can't be read")):
            with self.subTest(key):
                card = self.card(key)
                self.assertEqual(card.closed_to, closed_to)
                self.assertIn(
                    f'data-key="{key}" data-kind="{card.kind}" data-closed="{escape(closed_to)}"',
                    board.as_fragment([card], NOW, False),
                )

    def test_halted_work_says_what_halts_it_and_offers_what_would_help(self):
        self.track("A-1", halted=True)
        self.track("A-2", driver="person")
        for halt, note, calls, theirs in (
            (
                '{"repos": ["portal"]}',
                "the repo portal is halted. To resume it: python3 -m factory.supervisor resume --repo portal",
                ("context", "takeback", "release"),
                ("context", "release"),
            ),
            (
                '{"tickets": ["A-1", "A-2"]}',
                "halted",
                ("context", "takeback", "release", "resume"),
                ("context", "release", "resume"),
            ),
            ('{"all": true}', "all tickets are halted", ("context", "takeback", "release"), ("context", "release")),
        ):
            with self.subTest(halt):
                (self.state / "halt.json").write_text(halt)
                card = self.card("A-1")
                self.assertEqual((card.column, card.note, card.calls), (board.IDLE, note, calls))
                self.assertEqual(self.card("A-2").calls, theirs)
        (self.state / "halt.json").unlink()
        self.assertEqual((self.column("A-1"), self.card("A-1").note), (board.IDLE, "resuming"))
        self.assertEqual(self.card("A-1").calls, ("context", "takeback", "release", "halt"))
        self.assertEqual(self.card("A-2").calls, ("context", "handoff", "release", "halt"))

    def health(self, at, *problems):
        self.state.mkdir(exist_ok=True)
        (self.state / "health.json").write_text(
            json.dumps({"at": at, "problems": [{"key": key, "text": text} for key, text in problems]})
        )

    def test_a_ticket_that_cant_be_reached_says_so_on_its_own_card(self):
        self.track("A-1")
        self.track("A-2")
        self.health(NOW - 180, ("A-1", "Jira <did> not answer"))
        self.assertEqual([self.card(k).problem for k in ("A-1", "A-2")], ["Jira <did> not answer", ""])
        above = board.top(self.src, NOW)
        self.assertEqual((above.issues, above.late), ([], False))
        page = board.as_fragment(board.cards(self.src, NOW), NOW, False, above)
        self.assertEqual(page.count('<p class="problem">Jira &lt;did&gt; not answer</p>'), 1)
        self.assertIn('<p class="health" data-late="">Factory last checked 3m ago</p>', page)

    def test_a_problem_with_everything_is_at_the_top_once(self):
        self.track("A-1")
        self.health(NOW, ("", "Jira did not answer"), ("A-1", "Jira did not answer"), ("A-9", "Jira denied access"))
        self.assertEqual(self.card("A-1").problem, "")
        found = check.issue("Jira did not answer", "Check the url.", "Jira")
        self.assertEqual(board.top(self.src, NOW, setup=[found]).issues, [found])
        self.assertEqual(board._problems(self.src), {"A-9": "Jira denied access"})

    def test_a_problem_from_one_pass_waits_for_the_next(self):
        self.state.mkdir(exist_ok=True)
        for since, shown in ((NOW, 0), (NOW - 300, 1)):
            (self.state / "health.json").write_text(
                json.dumps({"at": NOW, "problems": [{"key": "", "text": "Jira did not answer", "since": since}]})
            )
            self.assertEqual(len(board.top(self.src, NOW).issues), shown)

    def test_a_service_that_answers_again_is_no_issue_before_the_next_pass(self):
        self.state.mkdir(exist_ok=True)
        (self.state / "health.json").write_text(
            json.dumps({
                "at": NOW,
                "problems": [
                    {"key": "", "text": text, "since": NOW - 300}
                    for text in ("Jira did not answer", "Jira denied access")
                ],
            })
        )

        def shown(looked, setup=()):
            return [one["text"] for one in board.top(self.src, NOW + 9, setup=list(setup), looked=looked).issues]

        self.assertEqual(shown(NOW - 1), ["Jira did not answer", "Jira denied access"])
        self.assertEqual(shown(NOW + 1), ["Jira denied access"])
        down = check.issue("Jira did not answer", "Check the url.", "Jira")
        self.assertEqual(shown(NOW + 1, [down]), ["Jira did not answer", "Jira denied access"])

    def test_a_signed_out_program_turns_the_agents_light_red(self):
        sign_in.seen(self.state, "/usr/local/bin/claude", time.time(), ok=False, signed_out=True)
        setup = board.Setup(self.config())
        setup.checked = True
        for now in (NOW, NOW + board.CONFIRM_SECONDS):
            above = setup.confirm(board.top(self.src, now), now)
        self.assertEqual(dict(above.lights)[check.AGENTS], "bad")
        said = next(one for one in above.issues if "signed out" in one["text"])
        self.assertIn("claude", said["text"])
        self.assertIn("type /login", said["fix"])
        sign_in.seen(self.state, "claude", time.time(), ok=True, signed_out=False)
        self.assertEqual([one for one in board.top(self.src, NOW).issues if "signed out" in one["text"]], [])

    def test_files_that_change_under_a_running_factory_are_an_issue(self):
        with mock.patch("factory.check.find", side_effect=lambda _: []), mock.patch.object(board, "version") as version:
            version.return_value = "2026.1.1 (abc)"
            setup = board.Setup(self.config())
            setup.look()
            self.assertEqual(setup.issues, [])
            version.return_value = "2026.1.2 (def)"
            setup.look()
        self.assertEqual([one["text"] for one in setup.issues], ["The factory's files changed while it was running"])

    def test_a_warning_does_not_make_the_setup_be_checked_more_often(self):
        warning = check.issue(check.NO_TESSERACT, "")
        for found, wait in (
            ([warning], board.CHECK_SECONDS),
            ([warning, check.issue("Jira did not answer", "", "Jira")], board.RECHECK_SECONDS),
        ):
            with self.subTest(wait=wait), mock.patch("factory.check.find", return_value=found):
                setup = board.Setup(self.config())
                setup.look()
                self.assertEqual(setup._wait(), wait)

    def test_a_slow_check_from_before_does_not_undo_a_newer_one(self):
        setup = board.Setup(self.config())

        def slow(_):
            with mock.patch("factory.check.find", return_value=[]):
                setup.look()
            return [check.issue("Jira did not answer", "", "Jira")]

        with mock.patch("factory.check.find", side_effect=slow):
            setup.look()
        self.assertEqual((setup.issues, setup.checked), ([], True))

    def test_an_error_in_a_pass_turns_the_light_of_its_own_service_red(self):
        self.state.mkdir(exist_ok=True)
        (self.state / "health.json").write_text(
            json.dumps({
                "at": NOW,
                "problems": [
                    {"key": "", "text": "Listing ready tickets failed", "since": NOW - 300, "service": "GitLab"}
                ],
            })
        )
        setup = board.Setup(self.config())
        setup.checked = True
        setup.confirm(board.top(self.src, NOW), NOW)
        self.assertEqual(
            setup.confirm(board.top(self.src, NOW), NOW + 11).lights,
            [("Jira", "ok"), ("GitLab", "bad"), ("Agents", "ok")],
        )

    def test_a_problem_is_shown_only_once_it_has_lasted(self):
        self.health(NOW)
        setup = board.Setup(self.config())
        down = [check.issue("Jira did not answer", "", "Jira")]

        def at(seconds, issues):
            above = setup.confirm(board.top(self.src, NOW, setup=issues), NOW + seconds)
            return len(above.issues), above.checking, [state for _, state in above.lights]

        self.assertEqual(at(0, []), (0, True, ["wait", "wait", "wait"]))
        setup.checked = True
        self.assertEqual(at(1, []), (0, False, ["ok", "ok", "ok"]))
        self.assertEqual(at(2, down), (0, True, ["wait", "ok", "ok"]))
        self.assertEqual(at(6, []), (0, False, ["ok", "ok", "ok"]))
        self.assertEqual(at(8, down), (0, True, ["wait", "ok", "ok"]))
        self.assertEqual(at(17, down), (0, True, ["wait", "ok", "ok"]))
        self.assertEqual(at(18, down), (1, False, ["bad", "ok", "ok"]))
        page = board.as_fragment([], NOW, False, setup.confirm(board.top(self.src, NOW, setup=down), NOW + 19))
        self.assertIn('data-state="bad" title="Jira: not connected">Jira</a>', page)

    def test_a_factory_that_stopped_checking_is_an_issue(self):
        for at, said, text in (
            (None, "Factory has not checked yet", "The factory isn't running"),
            (NOW - 3600, "Factory last checked 1h ago", "The factory has stopped checking"),
        ):
            with self.subTest(said):
                if at:
                    self.health(at)
                above = board.top(self.src, NOW)
                self.assertEqual([one["text"] for one in above.issues], [text])
                self.assertIn(f'data-late="yes">{said}<', board.as_fragment([], NOW, False, above))
                self.assertIn(f"{said}\n! {text}. ", board.as_text([], NOW, 120, above=above))

    def test_only_a_plan_or_go_ahead_can_be_approved(self):
        for record, approve in (
            ({"waiting": "plan and design approval"}, True),
            ({"waiting": "go-ahead to deploy"}, True),
            ({"waiting": "reporter answers"}, False),
            ({"waiting": "plan approval", "driver": "person"}, False),
            ({"waiting": "MR review", "mrs": "open", "ci": "passed"}, False),
        ):
            with self.subTest(record):
                self.track("A-1", **record)
                self.assertEqual(self.card("A-1").approve, approve)

    def test_a_reply_moves_the_ticket_from_needs_you_to_the_queue(self):
        for record in ({"waiting": "plan approval"}, {"failures": 5, "last_error": "exit code 3"}):
            with self.subTest(record=record):
                self.track("A-1", last_wake=1, **record)
                inbox.enqueue(self.state, "A-1", "comment", "what is this?")
                self.assertNotEqual(self.card("A-1").kind, board.NEXT)
                inbox.enqueue(self.state, "A-1", "user", "go ahead", from_person=True)
                card = self.card("A-1")
                self.assertEqual((card.kind, card.note), (board.NEXT, "your reply is queued for the agent"))
                inbox.drop(self.state, "A-1")

    def test_what_a_person_must_do_points_at_the_ticket(self):
        self.track("A-1", waiting="plan approval")
        self.assertEqual(self.card("A-1").note, "Waiting on: plan approval. Reply on the ticket to continue.")


class UnreadTest(BoardCase):
    def test_a_card_of_a_ticket_that_could_not_be_read_does_not_ask_to_close_it(self):
        for mrs in ("merged", "closed"):
            with self.subTest(mrs):
                self.track("A-1", waiting="MR review", mrs=mrs)
                self.assertIn("close the ticket", self.card("A-1").note.lower())
                self.track("A-1", waiting="MR review", mrs=mrs, unread=True)
                self.assertNotIn("close", self.card("A-1").note.lower())
                self.assertEqual(self.column("A-1"), board.IDLE)


class CardTest(BoardCase):
    def test_a_card_shows_what_is_known(self):
        self.track(
            "A-1",
            "Stage: publish (pass)\nNext: review\nWaiting on: MR review\nAttempts: 1/2\n",
            ci="failed",
            conflict=True,
            waiting="MR review",
        )
        (self.state / "watch").mkdir()
        (self.state / "watch" / "A-1.json").write_text('{"mrs": {"portal MR 7": {"state": "open", "ci": "failed"}}}')
        card = self.card("A-1")
        self.assertEqual(card.driver, "factory")
        self.assertEqual(dict(card.facts), {"Stages": "Done: publish; Next: review", "Attempts": "1/2"})
        self.assertEqual([item.text for item in card.repos["portal"]], ["MR 7 (open, CI failed)"])
        html = board.as_fragment([card], NOW, False)
        for gone in ("Driver", "CI", "Conflict", "Repos", "Stage", "Next"):
            self.assertNotIn(f"<dt>{gone}</dt>", html)
        self.assertIn("<dt>Driver</dt><dd>factory</dd>", board.as_html([card], NOW, 5))

    def test_a_card_links_to_its_ticket_and_mrs(self):
        self.track("A-1")
        (self.state / "watch").mkdir()
        for url, links in (("https://gitlab.x/web/portal/-/merge_requests/7", 2), ("javascript:alert(1)", 1), ("", 1)):
            with self.subTest(url):
                (self.state / "watch" / "A-1.json").write_text(
                    json.dumps(
                        {"url": "https://jira.x/browse/A-1", "mrs": {"portal MR 7": {"state": "merged", "url": url}}}
                    )
                )
                html = board.as_fragment(board.cards(self.src, NOW), NOW, False)
                self.assertEqual(re.findall(r'href="(.*?)"', html), ["https://jira.x/browse/A-1", url][:links])
                self.assertIn("MR 7 (merged)", html)

    def test_last_activity_is_the_latest_event_not_the_heartbeat(self):
        self.track("A-1", started=1)
        self.assertEqual(self.card("A-1").active, 1)
        log_event(self.state, "wake", "A-1")
        self.assertAlmostEqual(self.card("A-1").active, time.time(), delta=60)

    def test_files_that_are_missing_or_broken_do_not_break_the_board(self):
        self.track("A-1", None)
        self.track("A-2")
        (self.dir / "tickets" / "A-2" / "STATE.md").write_bytes(b"\xff\xfe no fields here")
        self.track("A-3")
        (self.state / "sessions" / "A-4.json").write_text("{half a rec")
        (self.state / "sessions" / "A-5.json").write_text("[1]")
        (self.state / "events.jsonl").write_text('{"at": 1, "key"\n[]\n')
        found = {c.key: c for c in board.cards(self.src, NOW)}
        stages = [dict(found[k].facts).get("Stages") for k in ("A-1", "A-2", "A-3")]
        self.assertEqual(stages, [None, None, "Done: build; Next: test"])
        self.assertEqual([found[k].column for k in ("A-4", "A-5")], [board.IDLE, board.IDLE])


class ViewTest(BoardCase):
    def fill(self):
        self.track("A-1", waiting="plan approval")
        self.track("A-2", driver="person")
        self.track("A-3")
        self.track("A-4", waiting="MR review", mrs="open", ci="running")
        self.track("A-5", failures=5, last_error="exit code 3")
        return board.cards(self.src, NOW)

    def test_both_views_show_the_same_columns_in_the_same_order(self):
        found = self.fill()
        text = board.as_text(found, NOW, 200)
        html = board.as_html(found, NOW, 5)
        heads = [f"{name} ({n})" for name, n in zip(board.COLUMNS, (2, 0, 1, 2), strict=True)]
        self.assertEqual(re.findall(r"<h2>(.*?)</h2>", html), heads)
        self.assertEqual(re.findall(r"(?m)^[A-Z].*\(\d\)$", text), [h.upper() for h in heads])
        self.assertEqual(board.COLUMNS[0], "Needs You")
        self.assertEqual(re.findall(r"A-\d", text), re.findall(r"A-\d", re.sub(r"<[^h].*?>", "", html)))

    def test_hostile_text_is_inert_in_both_views(self):
        self.track(
            "A-1",
            "Stage: <script>alert(1)</script>\x1b[2J\u202e\nWaiting on: nothing\n",
            waiting='"><img src=http://x/y>\x1b]0;title\x07',
        )
        found = board.cards(self.src, NOW)
        html = board.as_html(found, NOW, 5)
        self.assertNotIn("<script", html)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;script&gt;", html)
        for char in ("\x1b", "\x07", "\u202e"):
            self.assertNotIn(char, board.as_text(found, NOW, 200))

    def test_the_page_reloads_itself_and_loads_nothing(self):
        html = board.as_html(self.fill(), NOW, 7)
        self.assertIn('<meta http-equiv="refresh" content="7">', html)
        self.assertIn("default-src 'none'", html)
        self.assertNotRegex(html, r"https?://|<script|<link|\bsrc=|@import|url\(")

    def test_lines_fit_the_terminal(self):
        self.track("A-1", waiting="z" * 500)
        text = board.as_text(board.cards(self.src, NOW), NOW, 80)
        self.assertLessEqual(max(map(len, text.splitlines())), 80)
        self.assertEqual(text.count("z"), 500)

    def test_the_command_writes_only_its_page_and_needs_no_tracker(self):
        self.fill()
        config = self.config()
        before = {p: p.read_bytes() for p in self.dir.rglob("*") if p.is_file()}
        with redirect_stdout(StringIO()):
            self.assertEqual(board.main(["--config", config, "--html", "--once"]), 0)
        after = {p: p.read_bytes() for p in self.dir.rglob("*") if p.is_file()}
        page = self.state / "board.html"
        self.assertIn(b"Software Factory", after.pop(page))
        self.assertEqual(after, before)

    def test_the_command_prints_once_when_it_is_not_a_terminal(self):
        self.fill()
        out = StringIO()
        with redirect_stdout(out):
            board.main(["--config", self.config()])
        self.assertIn("NEEDS YOU (2)", out.getvalue())
        self.assertNotIn("\x1b", out.getvalue())

    def test_an_empty_factory_shows_empty_columns(self):
        self.assertIn("NEEDS YOU (0)", board.as_text(board.cards(self.src, NOW), NOW, 80))
        self.assertEqual(json.dumps(board.cards(self.src, NOW)), "[]")


class ExitTest(BoardCase):
    def test_a_check_that_has_begun_ends_before_the_board_does(self):
        config = self.dir / "factory.toml"
        config.write_text(f'[supervisor]\nstate_dir = "{self.state}"\n')
        code = """import sys, time
from pathlib import Path
from factory import board, check
begun, done = Path(sys.argv[2]), Path(sys.argv[3])
def find(config):
    begun.touch()
    time.sleep(0.5)
    done.touch()
    return []
check.find, check.used = find, lambda config: []
server, _ = board.make_board(board.Sources.from_config(sys.argv[1]), sys.argv[1], 0, 1)
while not begun.exists():
    time.sleep(0.01)
server.server_close()
"""
        begun, done = self.dir / "begun", self.dir / "done"
        subprocess.run([sys.executable, "-B", "-c", code, config, begun, done], check=True, timeout=60)
        self.assertTrue(done.exists())


if __name__ == "__main__":
    unittest.main()
