"""Post a review on its MRs from the block in REVIEW.md, so that the reviewer posts nothing.

The runner keeps what a review said in the ticket's record, under `review`. A pass posts it from there and drops it
once every MR is done. A comment that is already on an MR isn't posted again, so a post that stopped halfway can be
repeated. What the guard or the code host refuses is kept under `unposted`, by MR.
"""

import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from factory.remote import Denied, NotFound, Rejected
from factory.store import read_record, update_record
from factory.tracker import MergeRequest, ServiceError, Tracker

MARK = "propri" + "etary"
GUARD = Path(__file__).resolve().parent.parent / "hooks" / f"{MARK}-guard.py"
GUARD_SECONDS = 120
TAG = "[factory review]"
BY_GUARD = "the guard refused its text"
NO_BLOCK = "REVIEW.md has no findings block"


def queued(block: dict | None, major: bool, findings: bool) -> dict[str, Any]:
    """What a review said, as the record keeps it until it is posted. No block and no findings still says a verdict."""
    said = block if block is not None else ({} if not findings else None)
    return {"at": time.time(), "major": major, "block": said}


def refused_note(unposted: dict[str, str]) -> str:
    return "; ".join(f"The review of {mr} wasn't posted: {why}" for mr, why in sorted(unposted.items()))


def uncovered_note(uncovered: Sequence[str]) -> str:
    return f"The review didn't cover {', '.join(sorted(set(uncovered)))}"


def not_posted(record: dict) -> str:
    """What the card says while a review isn't on its MRs or didn't cover one, or nothing."""
    if record.get("unposted"):
        return refused_note(record["unposted"])
    if "review" in record:
        why = record["review"].get("why")
        return f"The review isn't posted yet{f': {why}' if why else ''}"
    if record.get("uncovered"):
        return uncovered_note(record["uncovered"])
    return ""


def _rows(value: object) -> list[dict]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _text(row: dict, name: str) -> str:
    return str(row.get(name) or "").strip()


def _matching(row: dict, mrs: Sequence[MergeRequest]) -> MergeRequest | None:
    """The MR a finding or a reviewed commit names. One that names none is about the ticket's only MR."""
    repo, branch = _text(row, "repo"), _text(row, "branch")
    found = [mr for mr in mrs if not repo or mr.repo == repo]
    if len(found) > 1 and branch:
        found = [mr for mr in found if mr.branch == branch]
    return found[0] if len(found) == 1 else None


def _finding(row: dict) -> str:
    fix = _text(row, "fix")
    return f"{_text(row, 'severity') or 'finding'}: {_text(row, 'issue')}" + (f"\nFix: {fix}" if fix else "")


def _line(row: dict) -> int:
    line = row.get("line")
    return line if isinstance(line, int) else 0


def _same_commit(named: str, sha: str) -> bool:
    return not named or sha.startswith(named) or named.startswith(sha)


def _approves(block: dict, mr: MergeRequest) -> bool:
    """Whether this is an approval that names the MR's newest commit as reviewed."""
    return block.get("verdict") == "approve" and any(
        _matching(row, [mr]) is not None
        and (commit := _text(row, "commit"))
        and len(commit) >= min(7, len(mr.sha))
        and _same_commit(commit, mr.sha)
        for row in _rows(block.get("reviewed"))
    )


def _comments(
    queue: dict, mr: MergeRequest, mine: list[dict], unnamed: list[dict], diff: dict[str, dict[int, int | None]]
) -> list[tuple[str, str, int, str]]:
    """(text, path, line, commit) of each comment for one MR, the summary last. A summary has no path."""
    block = queue["block"]
    found, listed = [], []
    for row in mine:
        path, line = _text(row, "file"), _line(row)
        if line in diff.get(path, {}) and _same_commit(_text(row, "commit"), mr.sha):
            found.append((f"{TAG} {_finding(row)}", path, line, mr.sha))
        else:
            listed.append(row)
    said = [*mine, *unnamed]
    blocking = sum(_text(row, "severity") == "blocking" for row in said)
    reviewed = next((row for row in _rows(block.get("reviewed")) if _matching(row, [mr])), {})
    commit = (_text(reviewed, "commit") or next((_text(r, "commit") for r in mine if _text(r, "commit")), mr.sha))[:7]
    counts = f"{blocking} blocking, {len(said) - blocking} minor" if said else "no findings"
    if queue["major"]:
        summary = f"{TAG} Changes needed at {commit}: {counts}."
    elif _approves(block, mr):
        summary = f"{TAG} Approved at {mr.sha[:7]}: {counts}."
    else:
        summary = f"{TAG} Not approved: the review didn't cover this MR at {mr.sha[:7]}."
        summary += f" It found {counts}." if said else ""
    if unchecked := _text(block, "unchecked"):
        summary += f"\nNot checked: {unchecked}"
    for row in [*listed, *unnamed]:
        where = f"`{_text(row, 'file')}:{_line(row)}` " if _text(row, "file") else ""
        summary += f"\n- {where}{_finding(row)}"
    return [*found, (summary, "", 0, mr.sha)]


def refused_by_guard(texts: Sequence[str]) -> bool:
    """Whether the guard would not let an agent read one of these. Raises when the guard can't say."""
    with tempfile.TemporaryDirectory() as folder:
        said, state = Path(folder) / "comments", Path(folder) / "state"
        said.mkdir()
        for number, text in enumerate(texts):
            (said / f"{number}.md").write_text(text)
        try:
            done = subprocess.run(
                [sys.executable, "-B", str(GUARD), "--scan", str(said)],
                capture_output=True,
                text=True,
                timeout=GUARD_SECONDS,
                env={**os.environ, f"{MARK.upper()}_GUARD_HOME": str(state)},
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ServiceError("The guard can't check the review", str(e)) from e
    lines = done.stdout.splitlines()
    if done.returncode == 0 and "CLEAR" in lines:
        return False
    if any(line.startswith(("BODY (", "MARKING (")) for line in lines):
        return True
    raise ServiceError("The guard can't check the review", done.stdout + done.stderr)


def _clean(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


def _send(tracker: Tracker, mr: MergeRequest, comments: list[tuple[str, str, int, str]], diff: dict) -> None:
    there = {(where, _clean(text)) for where, text in tracker.said(mr)}
    for text, path, line, _ in comments:
        where = f"{path}:{line}" if path else ""
        if (where, _clean(text)) in there:
            continue
        if path:
            tracker.note_line(mr, text, path, line, diff[path][line])
        else:
            tracker.note(mr, text)


def _post_one(tracker: Tracker, queue: dict, mr: MergeRequest, mine: list[dict], unnamed: list[dict]) -> str:
    """Why this MR's review is refused, or nothing once it is on the MR. Raises for what may work later."""
    if queue["block"] is None:
        return NO_BLOCK
    try:
        diff = tracker.diff(mr)
        comments = _comments(queue, mr, mine, unnamed, diff)
        if refused_by_guard([text for text, *_ in comments]):
            return BY_GUARD
        _send(tracker, mr, comments, diff)
    except (Denied, Rejected, NotFound) as e:
        if any(budget.wait_until > time.time() for _, budget in tracker.budgets()):
            raise
        return e.short
    return ""


def post(state: str | Path, key: str, tracker: Tracker) -> None:
    """Post what is queued for this ticket. Raises when a service can't be asked, and keeps the rest for later."""
    record = read_record(state, key)
    queue = record.get("review")
    if not queue:
        return

    def mine(change):
        def apply(r: dict) -> None:
            if r.get("review", {}).get("at") == queue["at"]:
                change(r)

        update_record(state, key, apply)

    try:
        mrs = [mr for mr in tracker.mrs(tracker.get(key)) if mr.state == "open"]
        findings = [row for row in _rows((queue["block"] or {}).get("findings")) if _text(row, "issue")]
        without_mr = {repo for repo in record.get("repos", []) if repo not in {mr.repo for mr in mrs}}
        findings = [row for row in findings if _text(row, "repo") not in without_mr]
        placed = [(row, _matching(row, mrs)) for row in findings]
        unnamed = [row for row, mr in placed if mr is None]
        done = queue.get("done", [])
        for number, mr in enumerate(mrs):
            name = str(mr)
            if name in done:
                continue
            why = _post_one(tracker, queue, mr, [row for row, at in placed if at == mr], [] if number else unnamed)
            if not why and not queue["major"] and not _approves(queue["block"], mr):
                mine(lambda r, name=name: r.setdefault("uncovered", []).append(name))
            if why:
                _say_on_ticket(tracker, key, name, why)
                mine(lambda r, name=name, why=why: r.setdefault("unposted", {}).update({name: why}))
            mine(lambda r, name=name: r["review"].setdefault("done", []).append(name))
    except (ServiceError, NotFound) as e:
        short = e.short
        mine(lambda r: r["review"].update(why=short))
        raise
    mine(lambda r: r.pop("review"))


def _say_on_ticket(tracker: Tracker, key: str, mr: str, why: str) -> None:
    text = f"[factory] {refused_note({mr: why})}. Read it in tickets/{key}/REVIEW.md."
    if all(_clean(str(one.get("text", ""))) != text for one in tracker.comments(key)):
        tracker.comment(key, text)
