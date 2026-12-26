"""Line Up, on Up Next: the tickets a person picked are claimed one after another, as soon as there is room."""

import json

from factory import line_up
from factory.board_tab import UP_NEXT, Extra, Source


def _lined(source: Source, now: float) -> str:
    return json.dumps(line_up.read(source.control))


EXTRA = Extra(
    area=UP_NEXT,
    views={"lined": _lined},
    style="""
.lined { margin: 0 0 12px; padding: 8px 12px; border: 1px solid var(--blue); border-radius: 6px; }
.lined[hidden] { display: none; }
#ready td .line { margin-left: 6px; white-space: nowrap; }
#ready td .line.on { border-color: var(--blue); }
""",
    script="""
const told = make("p", {className: "lined", hidden: true});
ready.querySelector("table").before(told);
let keys = [];

function draw() {
  for (const claim of ready.querySelectorAll("[data-claim]")) {
    const key = claim.dataset.claim, on = keys.includes(key);
    let button = claim.parentElement.querySelector(".line");
    if (!button) {
      button = make("button", {type: "button", className: "line"});
      button.dataset.line = key;
      addHot(button, "Shift+L");
      claim.after(button);
    }
    set(button, "textContent", on ? "Leave the Line" : "Line Up");
    button.classList.toggle("on", on);
  }
  told.hidden = !keys.length;
  set(told, "textContent", `In line: ${keys.join(", ")}. The factory claims them in this order, each as soon as there`
    + " is room and nothing it waits for is open.");
}

async function load() {
  keys = JSON.parse(await look("lined") ?? "[]");
  draw();
}

ready.addEventListener("click", (event) => {
  const key = event.target.dataset.line;
  if (!key) return;
  event.target.blur();
  once(told, async () => {
    if (await call(ready, "", `${keys.includes(key) ? "leaveline" : "lineup"} ${key}`)) await load();
  });
});
document.addEventListener("keydown", (event) => {
  if (hotName(event) !== "Shift+L" || event.ctrlKey || event.metaKey || event.altKey || event.repeat || ready.hidden
    || event.target.matches(TYPING) || document.querySelector("dialog[open]")) return;
  event.stopImmediatePropagation();
  ready.querySelector("tr[aria-selected=true] .line")?.click();
}, true);
new MutationObserver(draw).observe(ready.querySelector("tbody"), {childList: true});
tables.push({page: ready, draw() {}, onKey: () => false, load});
""",
    keys={"ready": {"Shift+L": "Line up the selected row, or take it out of the line"}},
)
