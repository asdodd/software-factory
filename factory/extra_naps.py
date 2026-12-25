"""Asleep: one line in the header after this computer slept, with since when. The factory stood still meanwhile."""

import json

from factory import naps
from factory.board_tab import Extra, Source

SHOWN_SECONDS = 86400


def _last(source: Source, now: float) -> str:
    return json.dumps([nap for nap in naps.read(source.state) if now - nap[1] < SHOWN_SECONDS][-1:])


EXTRA = Extra(
    views={"naps": _last},
    style="""
.nap { display: flex; align-items: center; gap: 12px; margin-top: 10px; padding: 8px 12px; background: var(--card);
  border: 1px solid var(--line); border-left: 4px solid var(--needs); border-radius: 6px; }
.nap[hidden] { display: none; }
.nap p { flex: 1; min-width: 0; margin: 0; overflow-wrap: anywhere; }
""",
    script="""
const LOOK_MS = 30000;
const said = make("p"), box = make("div", {className: "nap", hidden: true}, said);
const shut = make("button", {type: "button", className: "x", textContent: "\\u00d7", title: "Close"});
shut.setAttribute("aria-label", "Close");
addHot(shut, "X");
box.append(shut);
document.querySelector("header").append(box);

const clock = (at) => new Date(at * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
const spent = (minutes) => minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;

async function draw() {
  const [nap] = JSON.parse(await look("naps") ?? "[]");
  box.hidden = !nap || Number(localStorage.getItem("nap")) >= nap[1];
  if (box.hidden) return;
  const [from, to] = nap;
  box.dataset.to = to;
  set(said, "textContent", `This computer was asleep from ${clock(from)} to ${clock(to)}`
    + ` (${spent(Math.round((to - from) / 60))}). The factory did nothing then, and has gone on since.`);
}
shut.addEventListener("click", () => {
  localStorage.setItem("nap", box.dataset.to);
  box.hidden = true;
});
draw();
setInterval(draw, LOOK_MS);
""",
    keys={"X": "Close the line about the computer's sleep"},
)
