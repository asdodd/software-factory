"""The tour of the board: which steps it has, and how the page runs them.

A page's steps are declared by the file that owns it, as `tour` and `deeper` on its Tab or Extra; those of the
board's own pages are in factory.board_tour. Getting Started puts SCRIPT and STYLE on the page.
"""

from collections.abc import Set

from factory import board_tour
from factory.board_tab import (
    DASHBOARD,
    FOOT,
    LEARNING,
    MONITORING,
    OWN_PAGES,
    PLANNING,
    REPORTS,
    TICKETS,
    Extra,
    Step,
    Tab,
)

GROUPS = (DASHBOARD, TICKETS, PLANNING, MONITORING, REPORTS, LEARNING, FOOT)
MOST_STOPS = 40


def steps(off: Set[str], about: dict[str, str]) -> dict[str, object]:
    """The steps in the order of the sidebar, without what is switched `off`. `about` says what each page is, which
    its first step starts with.
    """
    from factory.board_tabs import EXTRAS, TABS, shown

    tabs = shown(TABS, off)
    parts: tuple[Tab | Extra, ...] = (*tabs, *shown(EXTRAS, off))
    pages = {name: (group or DASHBOARD, place) for group, place, name, *_ in OWN_PAGES}
    pages |= {tab.name: (tab.group or DASHBOARD, tab.place) for tab in tabs}

    def ordered(found: list[Step]) -> list[Step]:
        there = [one._replace(group=one.group or pages[one.page][0]) for one in found if one.page in pages]
        return sorted(there, key=lambda one: (GROUPS.index(pages[one.page][0]), pages[one.page][1], one.order))

    main = ordered([*board_tour.TOUR, *(one for part in parts for one in part.tour)])
    seen: set[str] = set()
    for at, one in enumerate(main):
        if one.page not in seen:
            main[at] = one._replace(more=" ".join(filter(None, (about.get(one.page), one.more))))
            seen.add(one.page)
    deeper: dict[str, list[dict[str, object]]] = {}
    for one in ordered([*board_tour.DEEPER, *(one for part in parts for one in part.deeper)]):
        deeper.setdefault(one.group, []).append(_said(one))
    return {"main": [_said(one) for one in (*board_tour.FIRST, *main, *board_tour.LAST)], "deeper": deeper}


def _said(step: Step) -> dict[str, object]:
    """Without what is left at its default, which the page fills in."""
    said: dict[str, object] = {
        name: value for name, value in step._asdict().items() if name != "order" and value not in ("", (), False, None)
    }
    if step.task:
        said["task"] = step.task._asdict()
    return {"page": step.page, **said}


STYLE = """
.tour { position: fixed; z-index: 4; bottom: 20px; left: 50%; transform: translateX(-50%); box-sizing: border-box;
  width: min(640px, 94vw); max-height: 60vh; overflow: auto; padding: 14px 18px; background: var(--card);
  border: 3px solid rgb(255 128 0); border-radius: 10px; box-shadow: 0 10px 40px rgb(0 0 0 / .5); }
.tour h2 { margin: 0 0 4px; padding: 0; border: 0; font-size: 16px; }
.tour p { margin: 0 0 12px; }
.tour div { display: flex; gap: 8px; align-items: center; }
.tour div span { margin-right: auto; color: var(--dim); }
.tour div { flex-wrap: wrap; }
.tour div select { width: auto; }
.tour .try { padding: 8px 12px; border-left: 4px solid rgb(255 128 0);
  background: rgb(255 128 0 / .12); font-weight: 600; }
.tour .try.done { border-color: var(--green); background: none; }
.tour .note { color: var(--dim); }
.tour .note button { margin-left: 8px; }
.tour .dive { border-color: rgb(255 128 0); }
.tour .ready { border-color: rgb(255 128 0); box-shadow: 0 0 0 3px rgb(255 128 0 / .5); }
.tour.right { left: auto; right: 20px; transform: none; }
.tour.left { left: calc(var(--side) + 20px); transform: none; }
body.practising > header .tour { bottom: 44px; }
dialog .tour { position: static; flex: none; transform: none; width: auto; margin: 12px; box-shadow: none; }
header .tour.goal { top: 50%; bottom: auto; transform: translate(-50%, -50%); padding: 22px 26px; }
.tour.goal h2 { margin-bottom: 8px; font-size: 20px; }
body.practising > header .tour.goal { bottom: auto; }
.toured { outline: 4px solid rgb(255 128 0); outline-offset: 4px; border-radius: 4px;
  animation: toured 1.2s ease-in-out infinite; }
nav.toured, nav .toured { outline-offset: -4px; }
@keyframes toured {
  0%, 100% { box-shadow: 0 0 0 4px rgb(255 128 0 / .35), 0 0 6px 4px rgb(255 128 0 / .3); }
  50% { box-shadow: 0 0 0 10px rgb(255 128 0 / .2), 0 0 26px 12px rgb(255 128 0 / .75); }
}
.here { position: fixed; inset: auto; margin: 0; padding: 4px 10px; overflow: visible; border: 2px solid white;
  border-radius: 14px; background: rgb(255 128 0); color: black; font-size: 13px; font-weight: 700;
  white-space: nowrap;
  pointer-events: none; box-shadow: 0 4px 14px rgb(0 0 0 / .4); transform: translateX(-50%); }
.here[data-way=down] { animation: nod .7s ease-in-out infinite alternate; }
.here[data-way=up] { animation: nod .7s ease-in-out infinite alternate-reverse; }
.here[data-way=left] { transform: translateY(-50%); animation: sway .7s ease-in-out infinite alternate; }
@keyframes nod { to { translate: 0 -8px; } }
@keyframes sway { to { translate: 8px 0; } }
@media (prefers-reduced-motion: reduce) { .toured, .here { animation: none; } }
"""

SCRIPT = """
const card = make("aside", {className: "tour", hidden: true, ariaLabel: "Tour"});
const name = make("h2"), text = make("p"), where = make("span");
const todo = make("p", {className: "try", hidden: true}), note = make("p", {className: "note", hidden: true});
const again = make("button", {type: "button", textContent: "Take Me Back"});
const jump = make("select", {ariaLabel: "Jump To"});
const dive = make("button", {type: "button", className: "dive"});
const back = make("button", {type: "button", textContent: "Back"});
const next = make("button", {type: "button", textContent: "Next"});
const leave = make("button", {type: "button", textContent: "Leave Tour"});
addHot(back, "K");
addHot(next, "J");
text.setAttribute("aria-live", "polite");
todo.setAttribute("aria-live", "polite");
const here = make("div", {className: "here", popover: "manual", ariaHidden: "true"});
card.append(name, text, todo, note, make("div", {}, where, jump, leave, dive, back, next));
document.body.append(here);
const head = document.querySelector("header");
let at = 0, looks = 0, marking = 0, stops = [], inside = null, above = "";
let TOUR = [], DEEP = {}, loading = null;
let deep = null, shownAt = 0, tried = 0, entered = false, entering = false, filled = [], demo = [];

/* A step's own file says only what differs from this. */
const filled_in = (one) => ({more: "", at: one.page ? `nav [data-page=${one.page}], [id=${one.page}] .bar h2` : "",
  needs: `nav [data-page=${one.page}]`, ...one});
const load = () => loading ??= look("start-tour").then((text) => {
  const found = JSON.parse(text ?? '{"main": [], "deeper": {}}');
  TOUR = found.main.map(filled_in);
  DEEP = Object.fromEntries(Object.entries(found.deeper).map(([group, list]) => [group, list.map(filled_in)]));
});

const present = (list = TOUR) => list.filter((one) => document.querySelector(one.needs)
  && !(one.real && document.body.classList.contains("practising")));
const kept = () => stops.findIndex((one) => one.name === localStorage.getItem("tour"));

/* A running tour keeps its list of steps: a page that draws late must not move it to another step. */
async function offer() {
  await load();
  if (!card.hidden) return;
  stops = present();
  const step = kept();
  take.firstChild.textContent = step > 0 ? `Continue the Tour (${step + 1} of ${stops.length})` : "Take the Tour";
  over.hidden = step <= 0;
}

/* The window in front, if any: whatever is behind it can't be clicked. */
const front = () => [...document.querySelectorAll("dialog:modal")].at(-1) ?? null;
const usable = (node, box) => node.getClientRects().length > 0 && (!box || box.contains(node));

const inSight = (node) => {
  const one = node.getBoundingClientRect(), tour = card.getBoundingClientRect();
  return one.top >= 0 && one.top < innerHeight - 40
    && (one.right <= tour.left || one.left >= tour.right || one.bottom <= tour.top || one.top >= tour.bottom);
};

/* The first of the step's choices that can be used, else the first that is on the page at all. */
function targets(one) {
  const found = [one.at].flat().filter(Boolean).map((choice) => [...document.querySelectorAll(choice)]);
  const box = front();
  return found.find((list) => list.some((node) => usable(node, box))) ?? found.find((list) => list.length) ?? [];
}

function hosted() {
  const box = front();
  if (box === inside && (!box || box.contains(card))) return box;
  if (box) {
    const bar = box.querySelector(".bar");
    if (bar) bar.after(card);
    else box.append(card);
  } else if (card.parentElement !== head) head.append(card);
  return inside = box;
}

function point(list) {
  const shown = list.find((node) => usable(node, front()));
  const key = front() ? front().id : "";
  if (!shown) return here.matches(":popover-open") && here.hidePopover();
  if (key !== above && here.matches(":popover-open")) here.hidePopover();
  above = key;
  if (!here.matches(":popover-open")) here.showPopover();
  const {top, bottom, left, right, width, height} = shown.getBoundingClientRect();
  const beside = shown.closest("nav") && width < 90, low = head.getBoundingClientRect().bottom;
  const under = !beside && top < Math.max(low, 44);
  here.textContent = beside ? "\\u25c0 Here" : under ? "\\u25b2 Here" : "\\u25bc Here";
  here.dataset.way = beside ? "left" : under ? "up" : "down";
  const x = beside ? right + 10 : Math.min(Math.max(left + Math.min(width / 2, 160), 40), innerWidth - 40);
  const y = beside ? top + Math.min(height, 60) / 2 : under ? Math.min(bottom, innerHeight - 60) + 10 : top - 36;
  Object.assign(here.style, {left: `${x}px`, top: `${Math.max(y, 4)}px`});
}

/* The middle if that leaves what is pointed at in sight, else whichever side does. */
function dock(list) {
  const {width, top, bottom} = card.getBoundingClientRect();
  const rects = list.filter((node) => usable(node, null)).map((node) => node.getBoundingClientRect());
  const edge = parseFloat(getComputedStyle(document.body).paddingLeft);
  const places = [["", (innerWidth - width) / 2], ["right", innerWidth - width - 20], ["left", edge]];
  const clear = places.find(([, x]) => rects.every((one) => one.right <= x || one.left >= x + width
    || one.bottom <= top || one.top >= bottom));
  for (const side of ["right", "left"]) card.classList.toggle(side, clear?.[0] === side);
}
function mark() {
  if (card.hidden) {
    for (const node of document.querySelectorAll(".toured")) node.classList.remove("toured");
    if (here.matches(":popover-open")) here.hidePopover();
    return;
  }
  const one = stops[at];
  if (one.opens && !entered && looks > 0) {
    entering = true;
    if (!(one.dialog && front()) && !(one.unless && document.querySelector(one.unless))) {
      one.opens.map((part) => document.querySelector(part)).find(Boolean)?.click();
    }
    entering = false;
    entered = one.dialog ? Boolean(front()) : targets(one).length > 0;
  }
  const box = hosted();
  const all = targets(one);
  const found = one.first ? all.filter((node) => usable(node, box)).slice(0, 1) : all;
  const wandered = Boolean(one.page) && (location.hash.slice(1) || "board") !== one.page
    || Boolean(box) && !found.some((node) => usable(node, box))
    || Boolean(one.dialog) && entered && !box;
  /* Nothing is asked that can't be done here: not on a real board what changes it, nor with nothing to click. */
  const can = one.task && !(one.task.practice && !document.body.classList.contains("practising"))
    && (tried > 0 || document.querySelector(one.task.at));
  const asked = can ? one.task : null;
  const finished = asked && tried >= asked.times;
  const choices = asked && !finished && !wandered
    ? [...document.querySelectorAll(asked.at)].filter((node) => usable(node, box)) : [];
  const tries = choices.length ? [choices.find(inSight) ?? choices[0]] : [];
  const wanted = wandered ? [again] : [...found, ...tries];
  for (const node of document.querySelectorAll(".toured")) if (!wanted.includes(node)) node.classList.remove("toured");
  for (const node of wanted) node.classList.add("toured");
  point(wandered ? [] : tries.length ? tries : found);
  dock(box || !one.at ? [] : wanted);
  todo.hidden = !asked;
  if (asked) set(todo, "textContent", finished ? "\\u2713 Nice, you did it." : `Try it: ${asked.say}`);
  todo.classList.toggle("done", Boolean(finished));
  next.classList.toggle("ready", Boolean(finished));
  const late = Date.now() - shownAt > 2000;
  note.hidden = !wandered && !(late && one.at && !found.some((node) => node.getClientRects().length));
  const behind = finished ? "Close the window when you're done. " : "This step is behind the open window. ";
  const said = wandered ? (box ? behind : "You've moved off this step. ")
    : "There is nothing here to point at yet. You can go on. ";
  if (note.dataset.said !== said + wandered) {
    note.dataset.said = said + wandered;
    note.replaceChildren(said, ...(wandered ? [again] : []));
  }
  const shown = [...found, ...tries].find((node) => !node.closest("nav, header") && usable(node, box));
  if (!shown || looks <= 0) return;
  looks -= 1;
  if (box) return shown.scrollIntoView({block: "nearest"});
  const {top, bottom} = shown.getBoundingClientRect(), low = Math.max(head.getBoundingClientRect().bottom, 0);
  const cut = bottom > innerHeight && top > low + 60;
  if (top < low || top > innerHeight * 0.55 || cut) window.scrollBy(0, top - low - 40);
}

/* What the step before changed goes back: filters and boxes it had you fill in, and the panel's width. */
function tidy() {
  for (const timer of demo) clearTimeout(timer);
  demo = [];
  for (const [field, value] of filled) {
    if (!field.isConnected || field.value === value) continue;
    field.value = value;
    field.dispatchEvent(new Event("input", {bubbles: true}));
    field.dispatchEvent(new Event("change", {bubbles: true}));
  }
  filled = [];
  widen(localStorage.getItem("wide") === "yes");
}

function closeAll() {
  head.append(card);
  inside = null;
  for (const box of [...document.querySelectorAll("dialog:modal")].reverse()) box.close();
}

function show(step) {
  tidy();
  at = step;
  looks = 3;
  tried = 0;
  entered = false;
  shownAt = Date.now();
  const one = stops[at];
  name.textContent = deep ? `${one.group}: ${one.name}` : one.name;
  text.textContent = one.more;
  where.textContent = `${deep ? "Deeper " : ""}${at + 1} of ${stops.length}`;
  jump.value = one.group;
  jump.hidden = Boolean(deep);
  back.hidden = at === 0;
  const last = at === stops.length - 1;
  next.textContent = last ? (deep ? "Back to Tour" : "Finish") : one.at ? "Next" : "Start Tour";
  const more = !deep && DEEP[one.group] && stops[at + 1]?.group !== one.group && present(DEEP[one.group]).length;
  dive.hidden = !more && !deep;
  dive.textContent = deep ? "Leave Deeper Tour" : `Dive Deeper Into ${one.group}`;
  card.classList.toggle("goal", !one.at);
  if (!deep) localStorage.setItem("tour", one.name);
  closeAll();
  if (one.page) location.hash = one.page;
  if (one.demo) {
    widen(true);
    demo = [setTimeout(() => widen(false), 1500)];
  }
  mark();
}
function returnFromDeep() {
  const {from} = deep;
  deep = null;
  stops = present();
  if (from < stops.length) return show(from);
  localStorage.removeItem("tour");
  end();
}
function end() {
  tidy();
  card.hidden = true;
  deep = null;
  clearInterval(marking);
  mark();
  /* A window the step opened closes with the tour. One you opened yourself stays. */
  if (stops[at].dialog) closeAll();
  card.remove();
  offer();
}
async function begin(from) {
  await load();
  if (!TOUR.length) return;
  deep = null;
  stops = present();
  jump.replaceChildren(...[...new Set(stops.map((one) => one.group))].map((group) => make("option",
    {textContent: group})));
  card.hidden = false;
  head.append(card);
  inside = null;
  clearInterval(marking);
  marking = setInterval(mark, 250);
  show(Math.max(from ?? kept(), 0));
}
back.addEventListener("click", () => show(at - 1));
next.addEventListener("click", () => {
  /* The board may have drawn more since the tour began, while you read what it is for. */
  if (!deep && !stops[at].at) stops = present();
  if (at < stops.length - 1) return show(at + 1);
  if (deep) return returnFromDeep();
  localStorage.removeItem("tour");
  end();
});
dive.addEventListener("click", () => {
  if (deep) return returnFromDeep();
  deep = {from: at + 1};
  stops = present(DEEP[stops[at].group]);
  show(0);
});
again.addEventListener("click", () => {
  looks = 3;
  entered = false;
  shownAt = Date.now();
  closeAll();
  if (stops[at].page) location.hash = stops[at].page;
  mark();
});
jump.addEventListener("change", () => {
  show(stops.findIndex((one) => one.group === jump.value));
  jump.blur();
});
leave.addEventListener("click", end);
/* What a step asks for counts wherever it is done, and the outline follows what you click at once. */
function watch(event) {
  if (card.hidden || entering || card.contains(event.target)) return;
  const asked = stops[at].task;
  if (asked && event.type === asked.on && event.target.closest?.(asked.at)) tried += 1;
  if (event.type === "click") setTimeout(mark);
}
for (const kind of ["click", "input", "change"]) document.addEventListener(kind, watch, true);
/* What a filter held before the step had you change it, so that the next step can put it back. */
document.addEventListener("focusin", (event) => {
  const field = event.target;
  const asked = stops[at]?.task;
  if (card.hidden || !asked || !field.matches("select, #filter") || !field.matches(asked.at)) return;
  if (!filled.some(([one]) => one === field)) filled.push([field, field.value]);
});
document.addEventListener("close", () => setTimeout(mark), true);
addEventListener("hashchange", () => setTimeout(mark));
take.addEventListener("click", () => begin(null));
over.addEventListener("click", () => begin(0));

"""
