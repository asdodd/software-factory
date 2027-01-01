"""Read Ticket: read a ready ticket on Up Next before you claim it."""

from html import escape

from factory.board_tab import UP_NEXT, Extra, Source, Step, Task
from factory.board_views import link, markdown
from factory.store import read_up_next


def _ticket(source: Source, now: float) -> str:
    for t in read_up_next(source.state)["tickets"]:
        if t["key"] == source.key:
            facts = " \u00b7 ".join(filter(None, [t["priority"], ", ".join(t["repos"]), t["status"]]))
            waits = f'<p class="waits">Waits for {escape(", ".join(t["waits_for"]))}</p>' if t["waits_for"] else ""
            text = markdown(t["text"]) if t.get("text") else "<p>The ticket has no text.</p>"
            return f"<h3>{escape(t['title'])}</h3><p>{link(t['key'], t['url'])} {escape(facts)}</p>{waits}{text}"
    return "<p>This ticket isn't up next any more.</p>"


EXTRA = Extra(
    area=UP_NEXT,
    views={"ticket": _ticket},
    keys={"ready": {"V": "Reads the ticket"}},
    style="""
#ready td .read { margin-right: 6px; white-space: nowrap; }
#ready td:last-child { white-space: nowrap; }
#ticket .page > h3 { margin: 0 0 6px; font-size: 17px; }
#ticket .page { overflow-wrap: anywhere; }
#ticket .take { margin-left: auto; }
""",
    dialogs="""
<dialog id="ticket" class="drawer" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" class="take" data-hot="Shift+C">Claim</button>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"></div></dialog>
""",
    script="""
const box = document.querySelector("#ticket"), page = box.querySelector(".page"), take = box.querySelector(".take");
const claimOf = (key) => ready.querySelector(`[data-claim="${key}"]`);

function draw() {
  for (const claim of ready.querySelectorAll("[data-claim]")) {
    if (claim.parentElement.querySelector(".read")) continue;
    const button = make("button", {type: "button", className: "read", textContent: "Read"});
    button.dataset.read = claim.dataset.claim;
    addHot(button, "V");
    claim.before(button);
  }
}

ready.addEventListener("click", async (event) => {
  const key = event.target.dataset.read;
  if (!key) return;
  box.dataset.key = key;
  box.querySelector("h2").textContent = key;
  page.textContent = "Loading...";
  take.disabled = claimOf(key)?.disabled ?? true;
  popUp(box);
  const text = await look(`ticket/${key}`) ?? "The board has stopped.";
  if (box.dataset.key !== key) return;
  page.innerHTML = text;
  page.scrollTop = 0;
});
take.addEventListener("click", () => {
  box.close();
  claimOf(box.dataset.key)?.click();
});
box.addEventListener("keydown", (event) => {
  if (!(event.key in SCROLL)) return;
  event.preventDefault();
  page.scrollBy({top: SCROLL[event.key]});
});
document.addEventListener("keydown", (event) => {
  if (hotName(event) !== "V" || event.ctrlKey || event.metaKey || event.altKey || event.repeat || ready.hidden
    || event.target.matches(TYPING) || document.querySelector("dialog[open]")) return;
  event.stopImmediatePropagation();
  ready.querySelector("tr[aria-selected=true] .read")?.click();
}, true);
new MutationObserver(draw).observe(ready.querySelector("tbody"), {childList: true});
""",
    deeper=(
        Step(
            "ready",
            "Reading a Ticket",
            "Read shows a ticket's whole text without claiming it.",
            at="#ready table",
            order=20,
            task=Task(
                "Press Read on a ticket, then close the window.",
                "#ready [data-read]",
            ),
        ),
    ),
)
