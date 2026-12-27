"""See What Needs You: one button that goes through the tickets that need a person, one after another."""

from factory.board_tab import DASHBOARD, IN_A_TICKET, Extra

EXTRA = Extra(
    area=DASHBOARD,
    keys={"board": {"N": "See What Needs You"}, IN_A_TICKET: {"N": "Next Ticket"}},
    style="""
header .next { border-color: var(--needs); font-weight: 600; }
header .next[hidden] { display: none; }
#context .bar .next { margin-left: auto; white-space: nowrap; }
#context .bar .next:not([hidden]) ~ .past, #context .bar .next:not([hidden]) ~ .see { margin-left: 0; }
""",
    script="""
const WANTED = ["answer", "stuck", "not-reviewed", "merge", "wrap-up"];
const start = make("button", {type: "button", className: "next", textContent: "See What Needs You", hidden: true});
const next = make("button", {type: "button", className: "next", textContent: "Next Ticket", hidden: true});
for (const button of [start, next]) addHot(button, "N");
claimed.after(start);
context.querySelector(".bar h2").after(next);

const kindOf = (key) => cards.get(key)?.node.dataset.kind;
const waiting = () => [...cards.keys()].filter((key) => WANTED.includes(kindOf(key)))
  .sort((a, b) => WANTED.indexOf(kindOf(a)) - WANTED.indexOf(kindOf(b)));

function draw() {
  const found = waiting();
  start.hidden = main.hidden || !found.length;

  next.hidden = !found.some((key) => key !== context.dataset.key);
}

start.addEventListener("click", () => openContext(waiting()[0]));
next.addEventListener("click", () => {
  if (reply.value.trim()) return say(answer, "Send your reply first, or clear it.");
  const found = waiting(), at = found.indexOf(context.dataset.key);
  context.close();
  openContext(found[(at + 1) % found.length]);
});
const seen = new MutationObserver(draw);
seen.observe(main, {childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "data-kind"]});
seen.observe(context, {attributes: true, attributeFilter: ["data-key", "open"]});
""",
)
