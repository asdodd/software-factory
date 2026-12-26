"""Whether a merged change to a skill, AGENTS.md or the model list helped, from the event log.

The supervisor logs a `kit_change` event when it first runs from a commit with such a change, so tickets are
compared by when the factory had it, not by when it was merged. Changes that arrive together are judged
together. A ticket counts before the change if it was ready or ended by then, and after it if it was claimed
since, so one that was part way counts on neither side.
"""

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median

from factory import recurring, trouble, version
from factory.driver import is_draft
from factory.store import kit_head_path, log_event, read_events, write_atomic

KIND = "kit_change"
TASK = "kit"
PATHS = (".claude/skills", "AGENTS.md", "docs/models.md")
DAYS, FEWEST, SHOWN_DAYS = 14, 5, 84
MEASURES = ("Failed Runs", "Second Reviews", "Corrections by a Person", "Time to a Ready MR")


def merged(kit: Path, old: str, new: str) -> list[str]:
    """One line for each change to PATHS that `new` brought to the branch since `old`, oldest first."""
    found = version._git(
        kit, "log", "--first-parent", "--diff-merges=first-parent", "--reverse", "--name-only",
        "--format=%x01%h%x02%s%x02%b%x02", f"{old}..{new}", "--", *PATHS,
    )  # fmt: skip
    changes = []
    for one in found.split("\x01")[1:]:
        commit, subject, body = one.split("\x02")[:3]
        title = body.strip().partition("\n")[0] if subject.startswith("Merge ") else ""
        changes.append(f"{commit} {title or subject}")
    return changes


def record(state: str | Path, kit: Path | None = None) -> None:
    """Log the changes the factory now runs with. The first look only remembers where the kit is.

    Nothing is logged for a kit that git can't read, and a remembered commit that is gone is replaced.
    """
    kit = kit or version.KIT
    path = kit_head_path(state)
    old = path.read_text().strip() if path.exists() else ""
    try:
        if not version._has_own_repo(kit):
            return
        head = version._git(kit, "rev-parse", "HEAD").strip()
        if old == head:
            return
        changes = merged(kit, old, head) if old else []
    except subprocess.CalledProcessError:
        if not old:
            return
        path.unlink()
        return
    except (OSError, subprocess.SubprocessError):
        return
    if changes:
        log_event(state, KIND, "-", commit=head[:12], changes=changes)
    write_atomic(path, head + "\n")


@dataclass(frozen=True)
class Side:
    """Means for each ticket, and the median time from claim to ready, on one side of a change."""

    tickets: int
    failed: float
    reviews: float
    corrections: float
    ready: float | None

    @property
    def values(self) -> tuple[float | None, ...]:
        return self.failed, self.reviews, self.corrections, self.ready


@dataclass(frozen=True)
class Verdict:
    commit: str
    at: float
    changes: list[str]
    before: Side
    after: Side

    @property
    def enough(self) -> bool:
        return min(self.before.tickets, self.after.tickets) >= FEWEST

    @property
    def better(self) -> list[str]:
        pairs = zip(MEASURES, self.before.values, self.after.values, strict=True)
        return [name for name, was, now in pairs if was is not None and now is not None and now < was]

    def closed(self, now: float) -> bool:
        return now >= self.at + DAYS * 86400


def _side(courses: list[trouble.Course]) -> Side:
    def each(values: list[int]) -> float:
        return mean(values) if values else 0.0

    times = [one.ready - one.began for one in courses if one.ready]
    return Side(
        len(courses),
        each([one.failed for one in courses]),
        each([max(one.reviews - 1, 0) for one in courses]),
        each([one.corrections for one in courses]),
        median(times) if times else None,
    )


def verdicts(state: str | Path, now: float) -> list[Verdict]:
    """The changes of the last SHOWN_DAYS, newest first."""
    events = read_events(state, now - (SHOWN_DAYS + 2 * DAYS) * 86400)
    changes = [e for e in events if e["kind"] == KIND and e["at"] >= now - SHOWN_DAYS * 86400]
    if not changes:
        return []
    courses = list(trouble.courses([e for e in events if e["kind"] != KIND and not is_draft(e["key"])]).values())
    found = []
    for change in reversed(changes):
        at, span = change["at"], DAYS * 86400
        done = [(one.ready or (one.last if one.ended else None), one) for one in courses]
        before = [one for when, one in done if when and at - span <= when < at]
        after = [one for when, one in done if when and at <= one.began < at + span]
        found.append(Verdict(change["commit"], at, change["changes"], _side(before), _side(after)))
    return found


def shown(value: float | None, measure: str) -> str:
    if value is None:
        return "none"
    return f"{round(value / 60)} min" if measure == MEASURES[-1] else f"{value:.1f}"


def _plan(one: Verdict) -> str:
    numbers = "\n".join(
        f"- {name}: {shown(was, name)} before, {shown(now, name)} after"
        for name, was, now in zip(MEASURES, one.before.values, one.after.values, strict=True)
    )
    listed = "\n".join(f"- {change}" for change in one.changes)
    text = (
        f"Nothing got better after the factory started to run with:\n\n{listed}\n\n"
        f"{one.before.tickets} tickets before, {one.after.tickets} after, per ticket:\n\n{numbers}\n\n"
        "Other changes and harder tickets count in these too. Open an MR that takes back the changes to skills, "
        "AGENTS.md or the model list, and leaves the rest."
    )
    return text[: recurring.PLAN_CHARS]


def suggest(state: str | Path, now: float | None = None) -> None:
    """Suggest once to take back each change after which nothing got better, when its DAYS are over."""
    now = time.time() if now is None else now
    found = [one for one in verdicts(state, now) if one.closed(now) and one.enough and not one.better]
    if not found:
        return
    with recurring.lock(state):
        known = {one["id"] for one in recurring.items(state)}
        for one in found:
            name = f"{TASK}{one.commit}"
            if name not in known:
                title = f"Take back {one.changes[-1]}"
                if len(one.changes) > 1:
                    title = f"Take back {len(one.changes)} kit changes, up to {one.commit}"
                item = recurring.Item(
                    id=name,
                    task=TASK,
                    repo=trouble._kit_name(),
                    title=title[: recurring.TITLE_CHARS],
                    plan=_plan(one),
                    state="new",
                    at=now,
                )
                recurring.write_item(state, item)
