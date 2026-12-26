"""Pick Features: switch each of the board's experiments on or off, and copy what to keep and what to drop."""

import re
from html import escape
from typing import TYPE_CHECKING

from factory.board_tab import AREAS, EVERYWHERE, WHOLE_BOARD, Extra, Source

if TYPE_CHECKING:
    from factory.board_tabs import Feature

ME, PAGES = "extra_pick_features", "Pages"


def _row(one: "Feature", on: bool) -> str:
    about = one.about.removeprefix("The ")
    name = re.split("[:,]", about)[0]
    return (
        f'<label><input type="checkbox" name="{one.file}"{" checked" if on else ""}>'
        f"<span><b>{escape(name)}</b>{escape(about.removeprefix(name))}</span></label>"
    )


def _features(source: Source, now: float) -> str:
    from factory import features
    from factory.board_tabs import FEATURES

    gone = features.off(source.control)
    groups: dict[str, list[str]] = {area: [] for area in (PAGES, *AREAS)}
    for one in FEATURES:
        if one.file != ME:
            area = one.part.area if isinstance(one.part, Extra) else PAGES
            groups[area].append(_row(one, one.file not in gone))
    return "".join(
        f'<details><summary><input type="checkbox" class="whole" aria-label="All of {area}"><b>{area}</b>'
        f"<span></span></summary>{''.join(rows)}</details>"
        for area, rows in groups.items()
        if rows
    )


EXTRA = Extra(
    area=WHOLE_BOARD,
    views={"features": _features},
    keys={EVERYWHERE: {"P": "Pick Features: switch the board's experiments on or off"}},
    style="""
#features { width: min(760px, 94vw); }
dialog#features details { border-top: 1px solid var(--line); }
dialog#features summary { display: flex; gap: 10px; align-items: center; padding: 10px 0; }
dialog#features summary::after { content: ""; width: 8px; height: 8px; margin: 0 6px 0 auto; border: solid;
  border-width: 0 2px 2px 0; transform: rotate(-45deg); transition: transform .2s; }
dialog#features [open] > summary::after { transform: rotate(45deg); }
dialog#features summary span { color: var(--dim); font-size: 13px; }
dialog#features details label { margin-left: 24px; }
#features label { display: flex; gap: 10px; padding: 7px 0; border-top: 1px solid var(--line); cursor: pointer; }
#features label span { min-width: 0; overflow-wrap: anywhere; color: var(--dim); }
#features label b { color: var(--ink); }
#features form.bar { position: sticky; bottom: 0; background: var(--card); }
#features form [role=status] { flex: 1; margin: 0; }
""",
    dialogs="""
<dialog id="features" class="small" tabindex="-1"><div class="bar"><h2>Pick Features</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><p>What is switched off here disappears from the board, which loads again. No file is deleted.</p>
<div class="all"></div></div>
<form class="bar"><p role="status"></p><button type="button" data-hot="C" data-copy>Copy My Picks</button>
<button data-hot="Shift+S">Save Picks</button></form></dialog>
""",
    script="""
const box = document.querySelector("#features"), list = box.querySelector(".all"), form = box.querySelector("form");
const open = side.querySelector("[data-keys]").cloneNode(true);
delete open.dataset.keys;
open.title = "Pick Features";
open.querySelector("svg").innerHTML = '<rect x="2" y="7" width="20" height="10" rx="5"/>'
  + '<circle cx="17" cy="12" r="2.5"/>';
open.querySelector("span").textContent = "Pick Features";
addHot(open, "P");
side.querySelector(".foot").prepend(open);

const inside = (part) => [...part.querySelectorAll("input[name]")];
const picks = (on) => inside(list).filter((one) => one.checked === on);
function count() {
  for (const group of list.querySelectorAll("details")) {
    const all = inside(group), on = all.filter((one) => one.checked).length, whole = group.querySelector(".whole");
    whole.checked = on === all.length;
    whole.indeterminate = on > 0 && on < all.length;
    group.querySelector("summary span").textContent = `${on} of ${all.length} on`;
  }
}
list.addEventListener("change", (event) => {
  if (event.target.matches(".whole")) {
    for (const one of inside(event.target.closest("details"))) one.checked = event.target.checked;
  }
  count();
});
const nameOf = (one) => `${one.parentElement.querySelector("b").textContent} (${one.name})`;

open.addEventListener("click", async () => {
  say(form, "");
  list.textContent = "Loading...";
  popUp(box);
  list.innerHTML = await look("features") ?? "The board has stopped.";
  count();
});
box.querySelector("[data-copy]").addEventListener("click", async () => {
  const listed = (on) => picks(on).map((one) => `- ${nameOf(one)}`).join("\\n") || "- nothing";
  const text = `Keep:\\n${listed(true)}\\n\\nDrop:\\n${listed(false)}`;
  try {
    await navigator.clipboard.writeText(text);
    say(form, "Copied.", true);
  } catch {
    say(form, "The browser did not allow copying.");
  }
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  once(form, async () => {
    if (await call(form, "", `features ${picks(false).map((one) => one.name).join(",") || "none"}`)) location.reload();
  });
});
""",
)
