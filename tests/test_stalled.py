"""Highlighting a ticket on which nothing has happened for too long."""

import os
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest import mock

from factory import board, inbox, naps
from factory.driver import hold_awake
from factory.store import log_event, naps_path, write_atomic
from tests.test_board import NOW, BoardCase

HOUR = 3600


class StalledTest(BoardCase):
    def said(self, hours, logs=None, **record):
        self.track("A-1", **{"started": NOW - hours * HOUR, **record})
        card = next(c for c in board.cards(self.src, NOW, logs) if c.key == "A-1")
        marked = " data-stalled" in board.as_fragment([card], NOW, False)
        self.assertEqual(marked, bool(card.stalled))
        return card.stalled

    @contextmanager
    def at_work(self, hours, role="work"):
        started = mock.patch("factory.driver.time.time", return_value=NOW - hours * HOUR)
        with started, hold_awake(self.state, "A-1", role):
            yield

    def test_a_ticket_that_nothing_will_wake_is_marked_after_an_hour(self):
        self.assertEqual(self.said(0.9), "")
        self.assertIn("Nothing has happened for 2h, and nothing is set to wake its agent", self.said(2))

    def test_what_waits_for_a_person_gets_a_day(self):
        for record, said in (
            ({"waiting": "your choice"}, "It has waited 1d for you"),
            ({"failures": 5, "last_error": "exit code 3"}, "It has waited 1d for you"),
            ({"driver": "person", "heartbeat": NOW - 25 * HOUR}, "Nothing has happened in your conversation for 1d"),
        ):
            with self.subTest(record=record):
                self.assertEqual(
                    self.said(23, **{**record, "heartbeat": NOW - 23 * HOUR} if "driver" in record else record), ""
                )
                self.assertEqual(self.said(25, **record), said)

    def test_any_event_starts_the_clock_again(self):
        with mock.patch("factory.store.time.time", return_value=NOW - 60):
            log_event(self.state, "wake", "A-1")
        self.assertEqual(self.said(5), "")

    def test_a_look_at_its_ci_does_not_start_the_clock_again(self):
        with mock.patch("factory.store.time.time", return_value=NOW - 60):
            log_event(self.state, "ci", "A-1", running=False)
        self.assertIn("Nothing has happened for 5h", self.said(5))
        self.assertIn("<span>5h</span>", board.as_fragment(board.cards(self.src, NOW), NOW, False))

    def test_a_silent_agent_is_marked_and_one_that_writes_is_not(self):
        logs = self.dir / "logs"
        (logs / "p").mkdir(parents=True)
        log = logs / "p" / "S-1.jsonl"
        log.write_text("{}\n")
        for role in ("work", "review"):
            with self.subTest(role), self.at_work(3, role):
                os.utime(log, (NOW - 120, NOW - 120))
                self.assertEqual(self.said(3, logs, sessions={role: "S-1"}), "")
                os.utime(log, (NOW - 2 * HOUR, NOW - 2 * HOUR))
                self.assertIn("Its agent has written nothing for 2h", self.said(3, logs, sessions={role: "S-1"}))

    def test_an_agent_whose_log_cannot_be_read_gets_longer(self):
        for hours, marked in ((3, False), (5, True)):
            with self.subTest(hours), self.at_work(hours):
                self.assertEqual("at work for" in self.said(hours), marked)

    def test_waiting_in_line_is_normal_only_while_an_agent_works(self):
        inbox.enqueue(self.state, "A-1", "continue", "Go on.")
        self.assertIn("It has waited 2h for its turn, and no agent is at work", self.said(2))
        self.track("A-2")
        with hold_awake(self.state, "A-2", "work"):
            self.assertEqual(self.said(2), "")

    def test_a_halted_ticket_and_the_time_the_computer_slept_do_not_count(self):
        self.assertEqual(self.said(50, stopped="halted by a person"), "")
        write_atomic(naps_path(self.state), f"[[{NOW - 4 * HOUR}, {NOW - HOUR / 2}]]")
        self.assertEqual(naps.slept(self.state, NOW - 5 * HOUR, NOW), 3.5 * HOUR)
        self.assertEqual(self.said(4), "")

    def test_ci_that_cannot_be_read_is_marked(self):
        self.assertIn("Its CI couldn't be read for 2h", self.said(2, waiting="MR review", mrs="open", ci="unknown"))

    def test_the_setting_moves_the_limit_and_0_turns_it_off(self):
        path = Path(self.config())
        text = path.read_text()
        for minutes, marked in ((60, True), (180, False), (0, False)):
            with self.subTest(minutes):
                path.write_text(text.replace("[supervisor]\n", f"[supervisor]\nstuck_minutes = {minutes}\n"))
                self.src = replace(self.src, stuck=board.Sources.from_config(str(path)).stuck)
                self.assertEqual(bool(self.said(2)), marked)

    def test_it_comes_first_among_those_of_its_priority(self):
        self.track("A-1", started=NOW - 60)
        self.track("A-2", started=NOW - 5 * HOUR)
        self.track("A-0", started=NOW - 90)
        self.assertEqual([card.key for card in board.cards(self.src, NOW)][0], "A-2")
        self.assertIn("! May be stuck", board.as_text(board.cards(self.src, NOW), NOW, 200))
