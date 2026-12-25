"""Pick Features: switch each of the board's experiments on or off, and copy what to keep and what to drop."""

import re
from html import escape

from factory.board_tab import Extra, Source

ME = "extra_pick_features"


def _features(source: Source, now: float) -> str:
    from factory import features
    from factory.board_tabs import FEATURES

    gone = features.off(source.control)
    rows = ""
    for one in FEATURES:
        if one.file == ME:
            continue
        about = one.about.removeprefix("The ")
        name = re.split("[:,]", about)[0]
        rows += (
            f'<label><input type="checkbox" name="{one.file}"{"" if one.file in gone else " checked"}>'
            f"<span><b>{escape(name)}</b>{escape(about.removeprefix(name))}</span></label>"
        )
    return rows


EXTRA = Extra(
    views={"features": _features},
    keys={"P": "Pick Features: switch the board's experiments on or off"},
    style="""
#features { width: min(760px, 94vw); }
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
side.querySelector("[data-keys]").before(open);
open.style.marginTop = "auto";
side.querySelector("[data-keys]").style.marginTop = 0;

const picks = (on) => [...list.querySelectorAll("input")].filter((one) => one.checked === on);
const nameOf = (one) => `${one.parentElement.querySelector("b").textContent} (${one.name})`;

open.addEventListener("click", async () => {
  say(form, "");
  list.textContent = "Loading...";
  popUp(box);
  list.innerHTML = await look("features") ?? "The board has stopped.";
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
