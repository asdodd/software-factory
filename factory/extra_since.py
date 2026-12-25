"""Since You Left: one line in the header, when a person comes back to the board, with what happened meanwhile."""

import json

from factory.board_tab import Extra, Source
from factory.driver import is_draft
from factory.metrics import EXPECTED, OUTCOMES
from factory.store import read_events

DAYS = 14
ANSWERED = ("clear", "prompt", "start", "retire", "wrap")


def _since(source: Source, now: float) -> str:
    """[[at, what, ticket], ...]. A ticket needs its person only while nothing has answered that."""
    found: list[tuple[float, str, str]] = []
    needs: dict[str, tuple[float, str, str]] = {}
    for e in read_events(source.state, now - DAYS * 86400):
        at, kind, key = e["at"], e["kind"], e["key"]
        if is_draft(key):
            continue
        if kind in ANSWERED:
            needs.pop(key, None)
        if kind == "flag":
            needs[key] = (at, "ready" if e.get("topic") in EXPECTED else "asks", key)
        elif kind == "retire":
            found.append((at, OUTCOMES.get(e["reason"], "closed"), key))
        elif kind == "wake" and not e["ok"]:
            found.append((at, "failed", key))
    return json.dumps(found + list(needs.values()))


EXTRA = Extra(
    views={"since": _since},
    style="""
.since { display: flex; align-items: center; gap: 12px; margin-top: 10px; padding: 8px 12px; background: var(--card);
  border: 1px solid var(--line); border-left: 4px solid var(--blue); border-radius: 6px; }
.since[hidden] { display: none; }
.since p { flex: 1; min-width: 0; margin: 0; overflow-wrap: anywhere; }
.since a { white-space: nowrap; }
""",
    script="""
{
  const AWAY_SECONDS = 30 * 60;
  const said = make("p");
  const shut = make("button", {type: "button", className: "x", textContent: "\\u00d7", title: "Close"});
  shut.setAttribute("aria-label", "Close");
  addHot(shut, "X");
  const more = make("a", {href: "#activity", textContent: "Open Activity", hidden: !PAGES.activity});
  const box = make("div", {className: "since", hidden: true}, said, more, shut);
  shut.addEventListener("click", () => { box.hidden = true; });
  document.querySelector("header").append(box);

  const many = (n, one, more) => `${n} ${n === 1 ? one : more}`;
  const spent = (minutes) => minutes < 120 ? `${minutes} minutes` : `${Math.round(minutes / 60)} hours`;

  async function tell(left) {
    const news = JSON.parse(await look("since") ?? "[]").filter(([at]) => at > left);
    const count = (what) => new Set(news.filter((one) => one[1] === what).map((one) => one[2])).size;
    const parts = [
      [count("merged"), "ticket merged", "tickets merged"], [count("closed"), "ticket closed", "tickets closed"],
      [count("ready"), "ready for you", "ready for you"], [count("asks"), "asks you something", "ask you something"],
      [count("failed"), "ticket had a failed run", "tickets had failed runs"],
    ].filter(([n]) => n).map(([n, one, more]) => many(n, one, more));
    const ago = spent(Math.round((Date.now() / 1000 - left) / 60));
    said.textContent = `Since you left, ${ago} ago: ${parts.join(", ") || "nothing new"}.`;
    box.hidden = false;
  }

  function here() {
    const now = Date.now() / 1000, left = Number(localStorage.getItem("here"));
    localStorage.setItem("here", now);
    if (left && now - left > AWAY_SECONDS) tell(left);
  }
  for (const name of ["pointerdown", "keydown"]) document.addEventListener(name, here, true);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) here(); });
  if (!document.hidden) here();
}
""",
    keys={"X": "Close the line about what happened since you left"},
)
