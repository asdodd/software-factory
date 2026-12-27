"""What a person must do about a ticket, in the words the supervisor posts and the board shows."""

from pathlib import Path

from factory import inbox
from factory.review_posts import refused_note, uncovered_note
from factory.store import read_watch

ON_REVIEWERS = ("mr review", "mr comments", "merge")
UNREVIEWED = "Fixed after the review, not reviewed again"


def nothing_left(state_dir: Path, key: str, record: dict) -> bool:
    """Whether every MR is merged, and its agent has nothing more to add to them."""
    looked = record.get("mrs") == "merged" and record.get("ci") != "unknown"
    idle = "waiting" not in record and "last_wake" in record and not inbox.pending(state_dir, key)
    resting = idle or record.get("waiting", "").lower() in ON_REVIEWERS or "wrapping" in record
    return bool(looked and resting) and not read_watch(state_dir, key).get("branches")


def attention(state_dir: Path, key: str, record: dict, stale: bool, max_failures: int) -> tuple[str, str] | None:
    """(topic, sentence) for what a person must do about this ticket, if anything."""
    if stale:
        return (
            "heartbeat",
            (
                f"The agent stopped responding and did not come back after {record['restarts']} "
                "restarts. It still holds the ticket; a person needs to look at the machine, or "
                "remove ai-claimed to free it."
            ),
        )
    if record.get("failures", 0) >= max_failures:
        return (
            "failures",
            (
                f"The agent's last {record['failures']} runs failed ({record.get('last_error')}), so "
                "it stopped retrying. Reply here once the cause is fixed."
            ),
        )
    if record.get("waiting", "").lower() in ON_REVIEWERS:
        return _with_reviewers(state_dir, key, record)
    if record.get("waiting"):
        return f"waiting:{record['waiting']}", f"Waiting on: {record['waiting']}. Reply here to continue."
    return None


def _with_reviewers(state_dir: Path, key: str, record: dict) -> tuple[str, str] | None:
    """What to tell people while the MRs are theirs to review. After a run, nothing until they are looked at again."""
    if record.get("ci") == "unknown" or (record.get("unread") and record.get("mrs") in ("merged", "closed")):
        return None
    if record.get("mrs") == "merged":
        return "merged", "Every MR is merged. Close the ticket, or reply here with what to do next, such as deploy."
    if record.get("mrs") == "closed":
        return "closed", "Every MR was closed without a merge. Reply here with what to change, or close the ticket."
    if record.get("ci") == "stuck":
        return "ci-stuck", "CI has run far longer than it usually takes. A person needs to look at it."
    if record.get("ci") == "canceled":
        return "ci-canceled", "CI was canceled, so nothing shows that the change passes. Run it again."
    clean = record.get("ci") in ("passed", "none") and not record.get("conflict")
    if record.get("mrs") == "open" and clean and not inbox.pending(state_dir, key):
        if record.get("unposted"):
            said = refused_note(record["unposted"])
            return "unposted", f"{said}. Read it in tickets/{key}/REVIEW.md before you merge."
        if "review" in record:
            return None
        if record.get("uncovered"):
            said = uncovered_note(record["uncovered"])
            return "uncovered", f"{said}. Review it yourself before you merge."
        note = "CI passed" if record["ci"] == "passed" else "No CI ran"
        said = f"{UNREVIEWED}. " if record.get("unreviewed") else ""
        return "ready", f"{said}{note} and the agent has nothing left to do. Ready for a person to review and merge."
    return None
