"""The To Review page: what is ready for a person to merge, the quickest first, with what to look at in each."""

from dataclasses import dataclass, field
from fnmatch import fnmatch
from html import escape

from factory.attention import attention
from factory.board_tab import Source, Tab
from factory.board_views import age, link
from factory.diffs import clones, diff, files
from factory.gates import DOC_FILE, PROTECTED, TEST_FILE
from factory.store import read_events, read_record, read_watch, tracked

DAYS = 30
SIZES = ((100, "Small"), (500, "Medium"))
NAMED = 3
NO_LIMIT = 10**9


@dataclass
class Review:
    """`lines` is None when no clone of the ticket is on this computer."""

    key: str
    title: str
    url: str
    since: float
    mrs: list[tuple[str, str]]
    lines: int | None = None
    counted: str = ""
    look: list[str] = field(default_factory=list)

    @property
    def size(self) -> str:
        if self.lines is None:
            return "Size Unknown"
        return next((name for most, name in SIZES if self.lines < most), "Large")


def _names(paths: list[str]) -> str:
    more = f" and {len(paths) - NAMED} more" if len(paths) > NAMED else ""
    return ", ".join(paths[:NAMED]) + more


def _read(source: Source, one: Review) -> None:
    changed = []
    for clone in clones(source, one.key):
        text = diff(clone)
        if text is None:
            return
        changed += list(files(text))
    if not changed:
        return
    added, gone = (sum(file.count(sign) for file in changed) for sign in "+-")
    one.lines = added + gone
    one.counted = f"{len(changed)} file{'s' if len(changed) > 1 else ''}, +{added} \u2212{gone}"
    paths = [file.name for file in changed]
    code = [path for path in paths if not TEST_FILE.search(path) and not DOC_FILE.search(path)]
    if code and len(code) + sum(bool(DOC_FILE.search(path)) for path in paths) == len(paths):
        one.look.append("No test changed")
    guarded = [path for path in paths if any(fnmatch(path, wanted) for wanted in PROTECTED)]
    if guarded:
        one.look.append(f"Changes how the repo is checked: {_names(guarded)}")
    deleted = [file.name for file in changed if file.note == "deleted"]
    if deleted:
        one.look.append(f"Deletes {_names(deleted)}")


def _waiting(source: Source, now: float) -> list[Review]:
    since = {
        e["key"]: e["at"]
        for e in read_events(source.state, now - DAYS * 86400)
        if e["kind"] == "flag" and e.get("topic") == "ready"
    }
    found = []
    for key in tracked(source.state):
        try:
            record, watch = read_record(source.state, key), read_watch(source.state, key)
        except (OSError, ValueError):
            continue
        told = attention(source.state, key, record, False, NO_LIMIT)
        if not told or told[0] != "ready":
            continue
        mrs = [(name, mr.get("url", "")) for name, mr in watch.get("mrs", {}).items() if mr.get("state") == "open"]
        one = Review(key, watch.get("title", ""), watch.get("url", ""), since.get(key, 0), mrs)
        _read(source, one)
        found.append(one)
    return sorted(found, key=lambda one: (one.lines is None, one.lines or 0, one.since))


def _row(one: Review, now: float) -> str:
    look = "".join(f"<li>{escape(text)}</li>" for text in one.look)
    mrs = " ".join(link(name, url) for name, url in one.mrs)
    waited = age(now - one.since).replace("now", "just now") if one.since else ""
    return (
        f"<section data-row><h3><b>{one.size}</b>{link(one.key, one.url)}"
        f" {escape(one.title)}<span>{waited and 'Ready ' + waited}</span></h3>"
        f"<p>{escape(one.counted)} {mrs}</p>{f'<ul>{look}</ul>' if look else ''}"
        f'<button type="button" data-review="{escape(one.key)}">View Changes</button></section>'
    )


def view(source: Source, now: float) -> str:
    found = _waiting(source, now)
    if not found:
        return "<p>Nothing is ready for you to review.</p>"
    return "".join(_row(one, now) for one in found)


TAB = Tab(
    place=5,
    name="review",
    title="To Review",
    icon='<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    view=view,
    style="""
.tab#review section { margin: 0 0 10px; padding: 12px 14px; background: var(--card); border: 1px solid var(--line);
  border-left: 4px solid var(--green); border-radius: 6px; overflow-wrap: anywhere; }
.tab#review h3 { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; font-size: 14px; }
.tab#review h3 b { padding: 0 8px; border: 1px solid var(--line); border-radius: 10px; font-size: 12px;
  line-height: 20px; }
.tab#review h3 span { margin-left: auto; color: var(--dim); font-weight: normal; }
.tab#review section p { margin: 6px 0; color: var(--dim); font-size: 13px; }
.tab#review ul { margin: 6px 0 10px; padding-left: 18px; }
.tab#review li { color: var(--needs); }
""",
    script="""
document.querySelector("#review").addEventListener("click", async (event) => {
  const key = event.target.dataset.review;
  if (!key) return;
  await openContext(key);
  context.querySelector(".bar .see")?.click();
});
""",
)
