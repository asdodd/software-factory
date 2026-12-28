import unittest

from factory import choosing
from factory.choosing import BUILD, PLAN, REVIEW, TRIAGE, Choice, Chooser, Known

BEST, GOOD, CHEAP = "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"
NOW = 1_000_000


def agent(**choose):
    return {
        "first": ["claude", "-p", "{prompt}"],
        "models": {"work": GOOD, "review": CHEAP},
        "efforts": {"work": "high"},
        "choose": {"ranking": [BEST, GOOD, CHEAP], **choose},
    }


def limit(left, unit="requests", size=100):
    return {"unit": unit, "left": left, "limit": size}


def known(limits, shares=(), at=NOW, **more):
    listed = [
        {"model": name, "name": name, "chosen": True, "shares": list(shares), "limits": found}
        for name, found in limits.items()
    ]
    return Known(listed, at, **more)


class DifficultyTest(unittest.TestCase):
    def pick(self, difficulty, step=BUILD, **more):
        return Chooser(agent(by_difficulty=True, **more), difficulty, now=NOW).choose(step)

    def test_an_easy_ticket_goes_one_model_down_and_a_hard_one_up(self):
        self.assertEqual(self.pick("easy"), Choice(CHEAP, "high", "easy ticket"))
        self.assertEqual(self.pick("medium"), Choice(GOOD, "high"))
        self.assertEqual(self.pick("hard"), Choice(BEST, "high", "hard ticket"))
        self.assertEqual(self.pick("easy", PLAN).model, CHEAP)
        for step in (TRIAGE, REVIEW):
            self.assertEqual(self.pick("hard", step).why, "")

    def test_a_ticket_without_a_difficulty_runs_on_the_defaults(self):
        self.assertEqual(self.pick(""), Choice(GOOD, "high"))

    def test_nothing_moves_while_the_switch_is_off(self):
        self.assertEqual(Chooser(agent(), "easy", now=NOW).choose(BUILD), Choice(GOOD, "high"))

    def test_no_model_below_the_lowest_and_then_the_effort_moves(self):
        self.assertEqual(self.pick("easy", lowest_model=GOOD), Choice(GOOD, "medium", "easy ticket"))
        self.assertEqual(self.pick("easy", lowest_model=GOOD, lowest_effort="high"), Choice(GOOD, "high"))

    def test_an_effort_the_model_lacks_becomes_the_next_lower_it_has(self):
        for offered, effort in ((["low", "medium"], "medium"), (["max"], "max"), ([], ""), (None, "high")):
            with self.subTest(offered):
                efforts = {} if offered is None else {GOOD: offered}
                chosen = Chooser(agent(), known=Known(efforts=efforts)).choose(BUILD)
                self.assertEqual(chosen.effort, effort)


class LimitsTest(unittest.TestCase):
    def pick(self, found, step=BUILD, builder="", **more):
        return Chooser(agent(by_limits=True, **more), "", found, NOW).choose(step, builder)

    def test_a_low_weekly_limit_moves_every_step_one_down(self):
        weekly = {name: [limit(20, choosing.WEEKLY)] for name in (BEST, GOOD, CHEAP)}
        chosen = self.pick(known(weekly))
        self.assertEqual(chosen, Choice(CHEAP, "high", "20% of the weekly limit is left"))
        weekly[GOOD] = weekly[BEST] = weekly[CHEAP] = [limit(21, choosing.WEEKLY)]
        self.assertEqual(self.pick(known(weekly)).model, GOOD)
        self.assertEqual(self.pick(known(weekly), below_percent=30).model, CHEAP)

    def test_few_requests_left_move_to_the_nearest_better_model_that_has_some(self):
        found = {BEST: [limit(90)], GOOD: [limit(5)], CHEAP: [limit(90)]}
        chosen = self.pick(known(found))
        self.assertEqual((chosen.model, chosen.why), (BEST, f"{GOOD} has 5 of 100 requests left"))
        found[BEST] = [limit(1)]
        self.assertEqual(self.pick(known(found)).model, CHEAP)
        self.assertEqual(self.pick(known(found), lowest_model=GOOD).model, GOOD)

    def test_a_model_that_shares_the_limit_is_no_help(self):
        found = known({GOOD: [limit(5)]}, shares=[BEST])
        self.assertEqual(self.pick(found).model, CHEAP)

    def test_what_nobody_reported_or_is_old_moves_nothing(self):
        for found in (Known(), known({GOOD: [limit(None)]}), known({GOOD: [limit(1)]}, at=NOW - 3601)):
            with self.subTest(found):
                self.assertEqual(self.pick(found), Choice(GOOD, "high"))

    def test_a_review_does_not_move_to_the_model_that_built_the_change(self):
        found = known({CHEAP: [limit(1)]})
        self.assertEqual(self.pick(found, REVIEW).model, GOOD)
        self.assertEqual(self.pick(found, REVIEW, builder=GOOD).model, BEST)


class StepsTest(unittest.TestCase):
    def test_steps_with_the_same_model_and_effort_share_a_run(self):
        one = agent()
        self.assertEqual(Chooser(one).until(TRIAGE), BUILD)
        one["models"]["plan"] = BEST
        self.assertEqual(Chooser(one).until(TRIAGE), TRIAGE)
        self.assertEqual(Chooser(one).until(PLAN), PLAN)
        one["models"]["triage"] = BEST
        one["efforts"]["triage"] = one["efforts"]["plan"] = "low"
        self.assertEqual(Chooser(one).until(TRIAGE), PLAN)

    def test_triage_runs_alone_when_the_difficulty_decides(self):
        self.assertEqual(Chooser(agent(by_difficulty=True)).until(TRIAGE), TRIAGE)

    def test_what_a_run_did_is_read_from_where_it_stopped(self):
        for start, following, steps in (
            (TRIAGE, "plan", [TRIAGE]),
            (TRIAGE, "approve", [TRIAGE, PLAN]),
            (TRIAGE, "review", [TRIAGE, PLAN, BUILD]),
            (PLAN, "build (after approval)", [PLAN]),
            (BUILD, "done", [BUILD]),
            (REVIEW, "respond", [REVIEW]),
        ):
            with self.subTest(following):
                self.assertEqual(choosing.worked(start, following), steps)

    def test_what_is_told_joins_steps_and_keeps_each_model_of_one(self):
        kept = choosing.note([TRIAGE, PLAN], Choice(GOOD, "high"), {})
        kept = choosing.add(kept, choosing.note([BUILD], Choice(BEST), {}))
        kept = choosing.add(kept, choosing.note([BUILD], Choice(BEST), {}))
        kept = choosing.add(kept, choosing.note([BUILD], Choice(GOOD), {}))
        self.assertEqual(choosing.told(kept), [f"Triage and Plan: {GOOD} (high)", f"Build: {BEST}, then {GOOD}"])

    def test_with_no_model_set_the_one_the_program_used_most_is_kept(self):
        used = {CHEAP: {"outputTokens": 3}, BEST: {"outputTokens": 90}}
        self.assertEqual(choosing.note([BUILD], Choice(""), used)[0]["model"], BEST)
        self.assertEqual(choosing.note([BUILD], Choice(""), {}), [])


class SettingsTest(unittest.TestCase):
    def test_a_switch_needs_defaults_and_a_ranking(self):
        self.assertEqual(choosing.lacking({"models": {}}), [])
        bare = {"models": {"work": GOOD}, "choose": {"by_limits": True}}
        self.assertEqual(choosing.lacking(bare), ["agent.models.review", "agent.choose.ranking"])
        self.assertEqual(choosing.lacking(agent(by_limits=True)), [])

    def test_the_effort_is_given_the_way_the_program_takes_it(self):
        for first, args in (
            (["jam", "claude", "-p"], ["--effort", "{effort}"]),
            (["/usr/local/bin/codex", "exec"], ["-c", 'model_reasoning_effort="{effort}"']),
            (["python3", "-c", "claude"], []),
        ):
            with self.subTest(first):
                self.assertEqual(choosing.effort_args({"first": first}), args)


if __name__ == "__main__":
    unittest.main()
