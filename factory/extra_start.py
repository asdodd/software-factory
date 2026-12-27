"""Getting Started: a tour of the board, how far this person's setup is, and what each repo still needs."""

import json
from html import escape

from factory import needed, onboard
from factory.board_tab import EVERYWHERE, WHOLE_BOARD, Extra, Source
from factory.config import load_config
from factory.names import names_of
from factory.store import finished, read_up_next, tracked


def _steps(source: Source) -> list[tuple[str, bool, str]]:
    waiting, now, done = read_up_next(source.state)["tickets"], tracked(source.state), finished(source.state)
    lacking = needed.missing(load_config(source.config))
    return [
        (
            "The settings are filled in",
            not lacking,
            "Open Settings. It lists what is missing, with a link to each.",
        ),
        (
            "A ticket is ready",
            bool(waiting or now or done),
            "Press New Ticket on Up Next, or give a ticket the label ai-ready and assign it to yourself.",
        ),
        ("A ticket is claimed", bool(now or done), "Press Claim on Up Next. Its agent starts by itself."),
        (
            "A ticket is finished",
            bool(done),
            "Answer what its card asks, then merge its MR where your code is. The factory never merges.",
        ),
    ]


def _start(source: Source, now: float) -> str:
    steps = _steps(source)
    rows = "".join(
        f'<li class="{"yes" if ok else "no"}"><b>{what}</b>{"" if ok else f"<p>{how}</p>"}</li>'
        for what, ok, how in steps
    )
    return f'<ul class="ticks" data-new="{"no" if steps[2][1] else "yes"}">{rows}</ul>'


def _repo(repo: onboard.Repo, under_way: str) -> str:
    missing = repo.missing
    parts = "".join(
        f'<li class="{"no" if part in missing else "yes"}">{part.name}{f": {part.why}" if part in missing else ""}</li>'
        for part in onboard.PARTS
        if missing is not None and not (repo.branch_only and part.name == "Agent instructions")
    )
    more = ""
    if repo.ready:
        said = "Ready"
        if missing:
            more = "<p>Tickets for the rest are worth making: agents do better work with them.</p>"
    elif repo.branch_only:
        said = "Needs a Profile"
        more = (
            "<p>It is branch-only, so its profile stays in the factory's folder. Start your agent there and type "
            f"<code>/onboard {escape(repo.name)}</code></p>"
        )
    elif under_way:
        said, more = "Being Set Up", f"<p>{escape(under_way)} does it.</p>"
    else:
        said = "Not Looked At" if missing is None else "Needs Setup"
        given = {"title": onboard.title(repo.name), "repo": repo.name, "text": onboard.ticket(repo)}
        note = "It isn't cloned here, so its files are unknown. " if missing is None else ""
        more = (
            f"<p>{note}An agent adds what the factory needs, in an MR that you merge.</p>"
            f'<button type="button" data-setup="{escape(json.dumps(given))}">Make Setup Ticket</button>'
        )
    return f'<li><b>{escape(repo.name)}</b> <span>{said}</span><ul class="ticks">{parts}</ul>{more}</li>'


def _repos(source: Source, now: float) -> str:
    waiting = {one["title"]: one["key"] for one in read_up_next(source.state)["tickets"]}
    working = set(tracked(source.state))
    titles = waiting | {title: key for key, (title, _) in names_of(source.state).items() if key in working}
    repos = onboard.look(load_config(source.config), source.tickets.parent)
    return f'<ul class="repos">{"".join(_repo(one, titles.get(onboard.title(one.name), "")) for one in repos)}</ul>'


EXTRA = Extra(
    area=WHOLE_BOARD,
    views={"start": _start, "start-repos": _repos},
    keys={EVERYWHERE: {"J, K": "Next and Back, in the tour"}},
    style="""
#start { width: min(680px, 94vw); }
#start h3 { margin: 20px 0 6px; font-size: 14px; }
#start p { margin: 4px 0; color: var(--dim); }
#start ul { margin: 0; padding: 0; list-style: none; }
#start .ticks li { padding-left: 24px; position: relative; margin: 4px 0; }
#start .ticks li::before { position: absolute; left: 2px; }
#start .yes::before { content: "\\2713"; color: var(--green); }
#start .no::before { content: "\\25CB"; color: var(--orange); }
#start .repos > li { padding: 10px 0; border-top: 1px solid var(--line); }
#start .repos > li > span { float: right; color: var(--dim); }
#start .repos button { margin-top: 4px; }
.welcome { display: flex; gap: 12px; align-items: center; margin: 0 0 16px; padding: 10px 14px;
  border: 1px solid var(--blue); border-radius: 8px; }
.welcome[hidden] { display: none; }
.welcome span { flex: 1; }
.tour { position: fixed; z-index: 4; bottom: 20px; left: 50%; transform: translateX(-50%); box-sizing: border-box;
  width: min(560px, 94vw); padding: 14px 18px; background: var(--card); border: 2px solid var(--blue);
  border-radius: 10px; box-shadow: 0 10px 40px rgb(0 0 0 / .5); }
.tour h2 { margin: 0 0 4px; padding: 0; border: 0; font-size: 16px; }
.tour p { margin: 0 0 12px; }
.tour div { display: flex; gap: 8px; align-items: center; }
.tour div span { margin-right: auto; color: var(--dim); }
.toured { outline: 3px solid var(--blue); outline-offset: 5px; border-radius: 4px; }
nav.toured { outline-offset: -3px; }
""",
    dialogs="""
<dialog id="start" class="small" tabindex="-1"><div class="bar"><h2>Getting Started</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><p>You write tickets and merge. In between, an agent plans, builds, tests and opens the merge
request (MR), and asks you when it can't decide something itself.</p>
<p class="go"><button type="button" data-tour data-hot="T">Take the Tour</button></p>
<h3>Your First Ticket</h3><div class="steps"></div>
<h3>What a Good Ticket Says</h3><p>What should change and why, in one repo or a few. One goal. And how to tell that it
is done, as things a person or a test can check.</p>
<h3>Your Repos</h3><p role="status"></p><div class="all"></div></div></dialog>
""",
    script="""
const box = document.querySelector("#start"), steps = box.querySelector(".steps"), all = box.querySelector(".all");
const open = side.querySelector("[data-keys]").cloneNode(true);
delete open.dataset.keys;
open.title = "Getting Started";
open.querySelector("svg").innerHTML = '<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>';
open.querySelector("span").textContent = "Getting Started";
side.querySelector(".foot [data-page=models]").before(open);

const TOUR = [
  ["board", "main", "The Dashboard", "Every ticket the factory works on is a card here. A column says who has to do "
    + "something next."],
  ["board", "main > section", "Needs You", "This is the only column you have to watch. An agent asked something, wants "
    + "a plan approved, or has an MR ready for you to merge."],
  ["board", "article", "A Card", "Click a card, or use the arrow keys, to select it. Type an answer in its box and "
    + "press Enter. View Full Context shows the plan and the whole conversation."],
  ["ready", "#ready", "Up Next", "Tickets that are ready wait here. Claim gives one to an agent. New Ticket makes one "
    + "without leaving the board."],
  ["done", "#done", "Completed Tickets", "Merge an MR where your code is, never here. The ticket then moves to this "
    + "page."],
  ["issues", "#troubles", "Factory Issues", "If the factory itself has a problem, it says so here, with how to fix it. "
    + "The lights at the top show what it is connected to."],
  ["board", "#all", "Halt All Tickets", "This stops every agent. Nothing is lost, and the same button starts them "
    + "again. One ticket can be halted on its card."],
  ["board", "nav", "That Is All", "The letter in a box on a button is its key. A drop-down's key opens it, and the up "
    + "and down arrows move between its pages. The last one holds Getting Started, and Hot Keys, which lists "
    + "them all."],
];
const card = make("aside", {className: "tour", hidden: true, ariaLabel: "Tour"});
const name = make("h2"), text = make("p"), where = make("span");
const back = make("button", {type: "button", textContent: "Back"});
const next = make("button", {type: "button", textContent: "Next"});
const leave = make("button", {type: "button", textContent: "End Tour"});
addHot(back, "K");
addHot(next, "J");
text.setAttribute("aria-live", "polite");
card.append(name, text, make("div", {}, where, leave, back, next));
document.querySelector("header").append(card);
let at = 0, marking = 0;

function mark() {
  const wanted = card.hidden ? null : document.querySelector(TOUR[at][1]);
  for (const one of document.querySelectorAll(".toured")) if (one !== wanted) one.classList.remove("toured");
  wanted?.classList.add("toured");
}
function show(step) {
  at = step;
  const [page, , title, words] = TOUR[at];
  name.textContent = title;
  text.textContent = words;
  where.textContent = `${at + 1} of ${TOUR.length}`;
  back.hidden = at === 0;
  next.hidden = at === TOUR.length - 1;
  location.hash = page;
  mark();
}
function end() {
  card.hidden = true;
  clearInterval(marking);
  mark();
}
function begin() {
  if (box.open) box.close();
  card.hidden = false;
  clearInterval(marking);
  marking = setInterval(mark, 500);
  show(0);
}
back.addEventListener("click", () => show(at - 1));
next.addEventListener("click", () => show(at + 1));
leave.addEventListener("click", end);
box.querySelector("[data-tour]").addEventListener("click", begin);

async function loadRepos() {
  all.innerHTML = await look("start-repos") ?? "The board has stopped.";
}
async function start() {
  say(box, "");
  if (!all.children.length) all.textContent = "Looking at your repos...";
  popUp(box);
  steps.innerHTML = await look("start") ?? "";
  await loadRepos();
}
open.addEventListener("click", start);
all.addEventListener("click", (event) => {
  const given = event.target.dataset.setup;
  if (!given) return;
  once(box, async () => {
    let said = "";
    if (!await call(box, "", `new ${given}`, (heard) => { said = heard; })) return;
    await renew("ready --now");
    await loadRepos();
    say(box, said);
  });
});

(async () => {
  if (location.hash === "#tour") return begin();
  if (localStorage.getItem("started")) return;
  const now = make("div", {innerHTML: await look("start") ?? ""});
  if (!now.querySelector("[data-new=yes]")) return;
  const go = make("button", {type: "button", textContent: "Getting Started"});
  const shut = make("button", {type: "button", className: "x", textContent: "\\u00d7", title: "Close"});
  shut.setAttribute("aria-label", "Close");
  const line = make("p", {className: "welcome"}, make("span", {textContent: "New here? See how it works, and what "
    + "your repos need."}), go, shut);
  const place = () => { line.hidden = main.hidden; };
  const hide = () => {
    line.remove();
    localStorage.setItem("started", "yes");
  };
  go.addEventListener("click", () => { hide(); start(); });
  shut.addEventListener("click", hide);
  main.before(line);
  addEventListener("hashchange", () => setTimeout(place));
  place();
})();
""",
)
