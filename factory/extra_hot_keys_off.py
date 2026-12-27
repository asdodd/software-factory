"""Hot keys on or off: Shift+O, or the switch in the Hot Keys pop-up, remembered in the browser."""

from factory.board_tab import EVERYWHERE, WHOLE_BOARD, Extra

EXTRA = Extra(
    area=WHOLE_BOARD,
    style="""
body.keys-off [data-label]:not([data-label="\\2190"], [data-label="\\2192"], [data-label^="Ctrl"])::after,
body.keys-off kbd { display: none; }
.keys-switch { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: center; margin: 0 0 16px; }
.keys-switch label { display: inline-flex; gap: 6px; align-items: center; font-weight: 600; }
.keys-switch span { color: var(--dim); }
.keys-mark { font-size: 12px; font-weight: 600; color: var(--needs); }
body:not(.wide) .keys-mark { position: absolute; top: 0; right: 0; font-size: 10px; }
.keys-said { position: fixed; inset: auto auto 20px calc(50% + var(--side) / 2); transform: translateX(-50%);
  box-sizing: border-box; width: max-content; max-width: calc(100vw - var(--side) - 24px); margin: 0;
  padding: 10px 16px; background: var(--card); color: var(--ink); border: 2px solid var(--blue);
  border-radius: 8px; box-shadow: 0 10px 40px rgb(0 0 0 / .5); }
""",
    script="""
const SAID_MS = 6000;
const TEXT_BOXES = "input:not([type=checkbox], [type=radio]), textarea, select, [contenteditable]";
const tab = side.querySelector("[data-keys]");
const mark = make("b", {className: "keys-mark", textContent: "Off"});
const box = make("input", {type: "checkbox"});
const how = make("span", {textContent: "Shift+O switches them off and on."});
document.querySelector("#keys .page").prepend(make("p", {className: "keys-switch"},
  make("label", {}, box, "Hot Keys"), how));
const said = make("p", {className: "keys-said", popover: "manual"});
said.setAttribute("role", "status");
document.body.append(said);
let off = localStorage.getItem("hot-keys") === "off";
let fade = 0;

function titles() {
  for (const one of document.querySelectorAll("[data-hot][title]")) {
    const suffix = ` (${one.dataset.hot})`;
    if (off && one.title.endsWith(suffix)) {
      one.title = one.title.slice(0, -suffix.length);
      one.dataset.untold = "yes";
    } else if (!off && one.dataset.untold) {
      delete one.dataset.untold;
      if (!one.title.endsWith(suffix)) one.title += suffix;
    }
  }
}

function draw() {
  document.body.classList.toggle("keys-off", off);
  box.checked = !off;
  if (off) tab.append(mark);
  else mark.remove();
  titles();
}

function turn(wanted) {
  off = wanted;
  localStorage.setItem("hot-keys", off ? "off" : "on");
  draw();
  said.textContent = off ? "Hot keys are off. Press Shift+O to switch them on again."
    : "Hot keys are on. Press Shift+O to switch them off.";
  if (said.matches(":popover-open")) said.hidePopover();
  said.showPopover();
  clearTimeout(fade);
  fade = setTimeout(() => said.hidePopover(), SAID_MS);
}

window.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing || event.target.matches(TEXT_BOXES)) return;
  if (hotName(event) === "Shift+O") {
    event.preventDefault();
    event.stopImmediatePropagation();
    if (!event.repeat) turn(!off);
  } else if (off && (event.key.length === 1 && event.key !== " " || ["Delete", "Backspace"].includes(event.key))) {
    event.stopImmediatePropagation();
  }
}, true);
box.addEventListener("change", () => turn(!box.checked));
new MutationObserver(() => { if (off) titles(); })
  .observe(document.body, {subtree: true, childList: true, attributes: true, attributeFilter: ["title", "data-hot"]});
draw();
""",
    keys={EVERYWHERE: {"Shift+O": "Switch hot keys off, or on again"}},
)
