"""Which model, and how much effort, works each step of a ticket.

A ticket has four steps: triage, plan, build and review. A person sets a default model and effort for each, in
[agent.models] and [agent.efforts]. Two switches in [agent.choose] let the factory move away from a default:

- `by_difficulty`: an easy ticket is planned and built one place lower in the ranking, a hard one one place higher.
- `by_limits`: when a limit has `below_percent` or less left, another model of the ranking takes over.

`ranking` lists the models a move may use, the best first. No move goes below `lowest_model` or `lowest_effort`.
Limits are only what the provider or Claude Code reported. What nobody reported changes nothing.
"""

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from factory import model_access
from factory.config import DEFAULT_AGENT
from factory.store import Model, ModelLimit, Worked

TRIAGE, PLAN, BUILD, REVIEW = STEPS = ("triage", "plan", "work", "review")
SAID = {TRIAGE: "Triage", PLAN: "Plan", BUILD: "Build", REVIEW: "Review"}
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
EASY, MEDIUM, HARD = "easy", "medium", "hard"
WEEKLY = "weekly limit"
KNOWN_SECONDS = 3600
"""A count of requests left that is older than this says nothing: most fill up again by then."""
FIRST_LOOK = (
    "python3 -B hooks/proprietary-guard.py --scan tickets/{key}/TICKET.md && cat tickets/{key}/TICKET.md "
    ".claude/skills/readiness/SKILL.md .claude/skills/triage/SKILL.md; "
    'for one in worktrees/{key}/*/; do echo "== $one"; git -C "$one" ls-files | head -200; done'
)
STARTS_TRIAGE = ("", "pull", "ready", "triage")
STARTS_PLAN = ("plan", "design")
DONE_BEFORE = {"plan": TRIAGE, "design": PLAN, "approve": PLAN, "build": PLAN}


@dataclass(frozen=True)
class Choice:
    """An empty model or effort leaves it to the agent's program."""

    model: str
    effort: str = ""
    why: str = ""


@dataclass(frozen=True)
class Known:
    """What was reported: the models' limits, when that was, and the efforts of each model."""

    limits: Sequence[Model] = ()
    at: float = 0
    efforts: Mapping[str, Sequence[str]] = field(default_factory=dict)


NOTHING = Known()


def program(command: Sequence[str]) -> list[str]:
    """The start of an agent's command, up to the program it runs: ["jam", "claude"]. Empty for one not known."""
    known = model_access.accesses()
    for at, part in enumerate(command):
        if part.rsplit("/", 1)[-1] in known:
            return list(command[: at + 1])
        if part.startswith("-"):
            break
    return []


def effort_args(agent: Mapping) -> list[str]:
    known = program(agent["first"])
    if agent.get("effort_args") or not known:
        return agent.get("effort_args") or []
    return list(model_access.accesses()[known[-1].rsplit("/", 1)[-1]].effort_args)


def model_for(agent: Mapping, step: str) -> str:
    """The default model of a step. Triage and plan go by the build's, and every step by `default`."""
    models = {name: model for name, model in agent["models"].items() if model and not model.startswith("<")}
    usual = models.get("default", "")
    return models.get(step) or (usual if step == REVIEW else models.get(BUILD, usual))


def defaults(agent: Mapping) -> dict[str, str]:
    """Each default model that is set, with the steps it is for, as `Triage, Plan, Build`."""
    found: dict[str, list[str]] = {}
    for step in STEPS:
        if model := model_for(agent, step):
            found.setdefault(model, []).append(SAID[step])
    return {model: ", ".join(steps) for model, steps in found.items()}


def effort_for(agent: Mapping, step: str) -> str:
    efforts = agent.get("efforts", {})
    return efforts.get(step) or ("" if step == REVIEW else efforts.get(BUILD, ""))


def lacking(agent: Mapping) -> list[str]:
    """The settings that picking by itself needs and that aren't there. Empty while nothing picks."""
    found = rules(agent)
    if not (found["by_difficulty"] or found["by_limits"]):
        return []
    models = agent.get("models", {})
    needed = {f"agent.models.{step}": models.get(step) or models.get("default") for step in (BUILD, REVIEW)}
    return [name for name, value in {**needed, "agent.choose.ranking": found["ranking"]}.items() if not value]


def rules(agent: Mapping) -> dict:
    return {**DEFAULT_AGENT["choose"], **agent.get("choose", {})}


def fitting(effort: str, offered: Sequence[str] | None) -> str:
    """The effort a model is run at when it doesn't offer this one: the next lower it has, else its lowest."""
    if not effort or offered is None or effort in offered or effort not in EFFORTS:
        return effort
    ranked = [one for one in EFFORTS if one in offered]
    lower = [one for one in ranked if EFFORTS.index(one) < EFFORTS.index(effort)]
    return lower[-1] if lower else ranked[0] if ranked else ""


def _percent(one: ModelLimit) -> float | None:
    return None if one["left"] is None else 100 * one["left"] / one["limit"]


class Chooser:
    """The choices for one ticket now."""

    def __init__(self, agent: Mapping, difficulty: str = "", known: Known = NOTHING, now: float | None = None):
        self.agent, self.difficulty, self.known = agent, difficulty, known
        self.now = time.time() if now is None else now
        self.rules = rules(agent)
        self.ranking = list(dict.fromkeys(self.rules["ranking"]))

    def _allowed(self) -> list[str]:
        """The ranking down to the lowest model."""
        lowest = self.rules.get("lowest_model")
        return self.ranking[: self.ranking.index(lowest) + 1] if lowest in self.ranking else self.ranking

    def _moved(self, chosen: Choice, by: int, why: str) -> Choice:
        """One place down (1) or up (-1) in the ranking. With no model there, the effort moves instead."""
        allowed = self._allowed()
        if chosen.model in allowed:
            to = allowed.index(chosen.model) + by
            if 0 <= to < len(allowed):
                return replace(chosen, model=allowed[to], why=why)
        offered = self.known.efforts.get(chosen.model, EFFORTS[:-1])
        efforts = [one for one in EFFORTS if one in offered]
        lowest = self.rules.get("lowest_effort")
        if chosen.effort in efforts:
            to = efforts.index(chosen.effort) - by
            if 0 <= to < len(efforts) and (
                by < 0 or lowest not in EFFORTS or EFFORTS.index(efforts[to]) >= EFFORTS.index(lowest)
            ):
                return replace(chosen, effort=efforts[to], why=why)
        return chosen

    def _low(self, model: str) -> str:
        """What is nearly used up of a model's own limits, or nothing."""
        if self.now - self.known.at > KNOWN_SECONDS:
            return ""
        for found in self.known.limits:
            if found["model"] != model:
                continue
            for one in found["limits"]:
                percent = _percent(one)
                if percent is not None and percent <= self.rules["below_percent"]:
                    return f"{model} has {one['left']} of {one['limit']} {one['unit']} left"
        return ""

    def _shares(self, model: str) -> set[str]:
        return {model, *(other for found in self.known.limits if found["model"] == model for other in found["shares"])}

    def _another(self, model: str, not_these: Iterable[str]) -> str:
        """The nearest better model that isn't low, else the nearest cheaper one."""
        allowed, barred = self._allowed(), set(not_these)
        if model not in self.ranking:
            return ""
        at = self.ranking.index(model)
        for one in [*reversed(allowed[:at]), *allowed[at + 1 :]]:
            if one not in barred and not self._low(one):
                return one
        return ""

    def _weekly(self) -> str:
        for found in self.known.limits:
            for one in found["limits"]:
                percent = _percent(one)
                if one["unit"] == WEEKLY and percent is not None and percent <= self.rules["below_percent"]:
                    return f"{round(percent)}% of the weekly limit is left"
        return ""

    def _within_limits(self, chosen: Choice, builder: str) -> Choice:
        if why := self._weekly():
            moved = self._moved(chosen, 1, why)
        elif why := self._low(chosen.model):
            to = self._another(chosen.model, self._shares(chosen.model))
            moved = replace(chosen, model=to, why=why) if to else chosen
        else:
            return chosen
        if moved.model != chosen.model and moved.model == builder and chosen.model != builder:
            other = self._another(
                moved.model, {builder, *(self._shares(chosen.model) if self._low(chosen.model) else ())}
            )
            return replace(moved, model=other) if other else chosen
        return moved

    def choose(self, step: str, builder: str = "") -> Choice:
        """`builder` is the model that built the change: a review moves to it only when a person set that."""
        chosen = Choice(model_for(self.agent, step), effort_for(self.agent, step))
        if self.rules["by_difficulty"] and step in (PLAN, BUILD):
            if self.difficulty == EASY:
                chosen = self._moved(chosen, 1, "easy ticket")
            elif self.difficulty == HARD:
                chosen = self._moved(chosen, -1, "hard ticket")
        if self.rules["by_limits"]:
            before = chosen
            chosen = self._within_limits(chosen, builder if step == REVIEW else "")
            if chosen != before and before.why:
                chosen = replace(chosen, why=f"{before.why}; {chosen.why}")
        return replace(chosen, effort=fitting(chosen.effort, self.known.efforts.get(chosen.model)))

    def until(self, step: str) -> str:
        """The last step a run that starts at this one works. Another model or effort takes its own run, and so does
        what follows triage while the difficulty decides."""
        if step not in (TRIAGE, PLAN):
            return step
        if step == TRIAGE and self.rules["by_difficulty"]:
            return TRIAGE
        mine = replace(self.choose(step), why="")
        for after in STEPS[STEPS.index(step) + 1 : STEPS.index(BUILD) + 1]:
            if replace(self.choose(after), why="") != mine:
                break
            step = after
        return step


def _stage(following: str) -> str:
    return following.lower().split("(")[0].strip(" .`")


def step_of(following: str) -> str:
    """The step that STATE.md's `Next:` belongs to. Everything after the plan is the build's, an approval too."""
    stage = _stage(following)
    return TRIAGE if stage in STARTS_TRIAGE else PLAN if stage in STARTS_PLAN else BUILD


def worked(start: str, following: str) -> list[str]:
    """The steps a run did that started at one and left this `Next:`."""
    if start == REVIEW:
        return [REVIEW]
    stage, first = _stage(following), STEPS.index(start)
    last = first if stage in STARTS_TRIAGE else STEPS.index(DONE_BEFORE.get(stage, BUILD))
    return list(STEPS[first : max(first, last) + 1])


def note(steps: Sequence[str], chosen: Choice, used: Mapping) -> list[Worked]:
    """What to keep of a run. With no model set, it is the one the agent's program says it used most."""
    model = chosen.model or max(used, key=lambda name: used[name].get("outputTokens", 0), default="")
    return [Worked(step=one, model=model, effort=chosen.effort, why=chosen.why) for one in steps] if model else []


def add(kept: list[Worked], fresh: Iterable[Worked]) -> list[Worked]:
    """Each model and effort of a step once, in the order they came."""
    kept = list(kept)
    for one in fresh:
        if not any(
            (was["step"], was["model"], was["effort"]) == (one["step"], one["model"], one["effort"]) for was in kept
        ):
            kept.append(one)
    return kept


def told(kept: Iterable[Worked]) -> list[str]:
    """As `Triage and Plan: claude-opus-5-6 (high)`, one line for steps next to each other that had the same."""
    listed = list(kept)
    lines: list[tuple[list[str], str]] = []
    for step in STEPS:
        used = [
            one["model"] + (f" ({one['effort']})" if one["effort"] else "") for one in listed if one["step"] == step
        ]
        if not used:
            continue
        said = ", then ".join(used)
        if lines and lines[-1][1] == said:
            lines[-1][0].append(SAID[step])
        else:
            lines.append(([SAID[step]], said))
    return [
        f"{', '.join(names[:-1])} and {names[-1]}: {said}" if names[1:] else f"{names[0]}: {said}"
        for names, said in lines
    ]


def only(key: str, start: str, last: str) -> str:
    """What to add to the prompt of a run that stops before the build, or nothing."""
    if last not in (TRIAGE, PLAN):
        return ""
    if last == TRIAGE:
        return (
            f"\nThis run does only readiness and triage for {key}, and should take few requests: aim for 4. It"
            " writes no "
            "code. Don't load factory-run or another skill. Start with this one command, then follow the triage skill "
            f'it prints, "A run that only triages":\n{FIRST_LOOK.format(key=key)}\n'
            "That limit is for this run only. The next one goes on in this session, on the model chosen for it."
        )
    steps, following = {
        (TRIAGE, PLAN): ("readiness, triage, plan and design", "build"),
        (PLAN, PLAN): ("plan and design", "build"),
    }[start, last]
    return (
        f"\nIn this run, do only {steps} for {key}, and write no code. What follows runs on the model or effort chosen "
        f"for it, in this same session. So write STATE.md with `Next: {following}` and its `Difficulty:`, and end the "
        "run. Stop for a person only where factory-run says to. That limit is for this run only."
    )


def goes_on(key: str, step: str, before: Iterable[Worked]) -> str:
    """What to add to the prompt of the run after one that stopped before the build, or nothing."""
    done = {one["step"] for one in before}
    if step not in (PLAN, BUILD) or not done or done & {BUILD, REVIEW}:
        return ""
    return (
        "\nThe earlier run in this session was told to stop after its own steps. That limit is over. This run is the "
        f"next one: load factory-run now, and go on with {key} from `Next:` in STATE.md."
    )
