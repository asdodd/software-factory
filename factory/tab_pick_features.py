"""The Pick Features page: switch each of the board's experiments on or off, and copy what to keep and what to drop."""

import re
from html import escape
from typing import TYPE_CHECKING

from factory.board_tab import AREAS, FOOT, Extra, Source, Tab

if TYPE_CHECKING:
    from factory.board_tabs import Feature

ME, PAGES = "tab_pick_features", "Pages"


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


TAB = Tab(
    group=FOOT,
    place=91,
    name="features",
    title="Pick Features",
    icon='<rect x="2" y="7" width="20" height="10" rx="5"/><circle cx="17" cy="12" r="2.5"/>',
    view=_features,
    keys={"features": {"C": "Copy My Picks", "Shift+S": "Save Picks"}},
    style="""
.tab#features { max-width: 760px; overflow: visible; }
.tab#features details { border-top: 1px solid var(--line); }
.tab#features summary { display: flex; gap: 10px; align-items: center; padding: 10px 0; cursor: pointer; }
.tab#features summary::after { content: ""; width: 8px; height: 8px; margin: 0 6px 0 auto; border: solid;
  border-width: 0 2px 2px 0; transform: rotate(-45deg); transition: transform .2s; }
.tab#features [open] > summary::after { transform: rotate(45deg); }
.tab#features summary span { color: var(--dim); font-size: 13px; }
.tab#features details label { margin-left: 24px; }
.tab#features label { display: flex; gap: 10px; padding: 7px 0; border-top: 1px solid var(--line); cursor: pointer; }
.tab#features label span { min-width: 0; overflow-wrap: anywhere; color: var(--dim); }
.tab#features label b { color: var(--ink); }
.tab#features form.bar { position: sticky; bottom: 0; margin: 0; padding: 10px 0; background: var(--bg);
  border-top: 1px solid var(--line); }
.tab#features form [role=status] { flex: 1; margin: 0; }
""",
    body="""
<p>What is switched off here disappears from the board, which loads again. No file is deleted.</p>
<div class="found"></div>
<form class="bar"><p role="status"></p><button type="button" data-hot="C" data-copy>Copy My Picks</button>
<button data-hot="Shift+S">Save Picks</button></form>
""",
    script="""
const page = document.querySelector("#features"), list = page.querySelector(".found");
const form = page.querySelector("form");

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

new MutationObserver(count).observe(list, {childList: true});
addEventListener("hashchange", () => say(form, ""));
page.querySelector("[data-copy]").addEventListener("click", async () => {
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
