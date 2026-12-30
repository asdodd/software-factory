"""The Getting Started page: a tour, what the board can do, your setup progress, and what each repo still needs."""

import json
import re
from collections.abc import Set
from html import escape
from typing import NamedTuple

from factory import learning, needed, onboard
from factory.board_tab import (
    DASHBOARD,
    EVERYWHERE,
    FOOT,
    FULL_CONTEXT,
    MONITORING,
    PLANNING,
    REPORTS,
    TICKETS,
    UP_NEXT,
    Source,
    Tab,
)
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


def _done(source: Source) -> bool:
    return all(ok for _, ok, _ in _steps(source))


GOOD_TICKET = (
    "<h3>What a Good Ticket Says</h3><p>What should change and why, in one repo or a few. One goal. And how to tell "
    "that it is done, as things a person or a test can check.</p>"
)
IN_A_TICKET, ALL_PAGES = "In a Ticket's Full Context", "On Every Page"
GROUPS = (DASHBOARD, TICKETS, PLANNING, MONITORING, REPORTS, FOOT, IN_A_TICKET, ALL_PAGES)


class Item(NamedTuple):
    """One thing the board can do. `go` is the page its button opens, `keys`, `context`, or nothing when `show`
    names what its button points out. `under` is the page an addition is listed with.
    """

    group: str
    name: str
    about: str
    go: str = ""
    show: str = ""
    under: str = ""


KEYS_AND_SWITCH = (
    "The keys for the page you are on, and the switch that turns them off. A letter in a box is a button's key."
)

OWN = (
    Item(DASHBOARD, "Dashboard", "Every ticket the factory works on, as a card under who has to act next.", "board"),
    Item(TICKETS, "Up Next", "Tickets that are ready and wait for an agent. Claim gives one to it.", "ready"),
    Item(
        TICKETS,
        "Completed Tickets",
        "What is finished, from this computer and your others. Merge in your code tool: the factory never does.",
        "done",
    ),
    Item(TICKETS, "Recurring Tasks", "Work an agent looks for on a schedule, and suggests to you.", "recurring"),
    Item(FOOT, "Model Usage", "Every model you can use, and what is left of its limits.", "models"),
    Item(FOOT, "Factory Issues", "Problems with the factory itself, and how to fix each one.", "issues"),
    Item(ALL_PAGES, "Hot Keys", "The keys for the page you are on. A letter in a box is a button's key.", "keys"),
    Item(
        ALL_PAGES,
        "Halt All Tickets",
        "Stops every agent. Nothing is lost, and the same button starts them again.",
        show="#all button",
    ),
    Item(ALL_PAGES, "Collapse Sidebar", "Makes the left panel narrow or wide.", show="nav [data-toggle]"),
)

PARTS = (
    Item(
        DASHBOARD,
        "What Is New",
        "A number in the left panel counts what you haven't read. A click on a row marks it read, and the row's Mark "
        "Unread undoes that.",
        "board",
        under="board",
    ),
    Item(
        DASHBOARD,
        "May Be Stuck",
        "A card gets a dashed outline when nothing has moved for too long, and says what you can do.",
        "board",
        under="board",
    ),
    Item(
        PLANNING,
        "Plan With an Agent",
        "Say what you want. It drafts the tickets, their order and the architecture, and asks what it can't know.",
        "planning",
        under="planning",
    ),
    Item(
        MONITORING,
        "Check Operations With an Agent",
        "It reads the checks and the logs, tells you what is wrong, and can suggest a ticket.",
        "environments",
        under="environments",
    ),
    Item(
        MONITORING,
        "Tickets About the Same Problem",
        "Make Ticket first shows open tickets that look alike, so that one problem doesn't get two.",
        "fixes",
        under="fixes",
    ),
    Item(
        MONITORING,
        "Paste Keys",
        "Give an environment the keys its checks need. The factory uses them itself, and no agent is given them.",
        "environment-settings",
        under="environment-settings",
    ),
    Item(
        FOOT,
        "Set Up With Agent",
        "An agent asks how you work and proposes the settings. Your button saves them.",
        "settings",
        under="settings",
    ),
    Item(
        FOOT,
        "Models by Step",
        "Pick a model for each step of a ticket, rank your models, and let difficulty or limits decide.",
        "settings",
        under="settings",
    ),
    Item(
        FOOT,
        "Several Branches",
        "Set up more than one main branch of a repo. A ticket can then have an MR into each.",
        "start",
        under="start",
    ),
)


def _sentence(text: str) -> str:
    """Without the words that say where it is: the page lists it there."""
    text = re.sub(r"^(on|in) [^.]+\. ", "", text, flags=re.IGNORECASE)
    return text[:1].upper() + text[1:]


def items(off: Set[str] = frozenset()) -> list[Item]:
    """The board's own pages, then each page and addition that is on, described by its own file."""
    from factory.board_tabs import FEATURES

    found = list(OWN)
    on = [one for one in FEATURES if one.file not in off]
    for one in on:
        if isinstance(one.part, Tab):
            said = one.about.partition(": ")[2]
            found.append(Item(one.part.group, one.part.title, _sentence(said), one.part.name))
    groups = {item.go: item.group for item in found if item.go and item.group != ALL_PAGES}
    for one in on:
        if isinstance(one.part, Tab):
            continue
        name, _, said = one.about.partition(": ")
        name = re.sub(r" on (Up Next|Settings)$", "", name)
        page = one.part.page or {DASHBOARD: "board", UP_NEXT: "ready", FULL_CONTEXT: "context"}[one.part.area]
        if page == "keys":
            at = next(i for i, item in enumerate(found) if item.go == page)
            found[at] = found[at]._replace(about=KEYS_AND_SWITCH)
        elif page == "context":
            found.append(Item(IN_A_TICKET, name, _sentence(said), page))
        elif one.part.page == "board":
            found.append(Item(ALL_PAGES, name, _sentence(said), page))
        elif page in groups:
            found.append(Item(groups[page], name, _sentence(said), page, under=page))
    return found + [part for part in PARTS if part.under in groups]


def _item(item: Item, inside: str) -> str:
    target = f'data-show="{escape(item.show)}"' if item.show else f'data-go="{item.go}"'
    word = "Show" if item.show else "Open"
    return (
        f'<li><div><p><b>{escape(item.name)}</b> {escape(item.about)}</p><button type="button" {target} '
        f'aria-label="{word} {escape(item.name)}">{word}</button></div>{f"<ul>{inside}</ul>" if inside else ""}</li>'
    )


def _off(source: Source) -> Set[str]:
    from factory import features

    return features.off(source.control)


def _can(source: Source, now: float) -> str:
    found = items(_off(source))
    shut = "" if _done(source) else " open"
    said = []
    for group in GROUPS:
        rows = "".join(
            _item(one, "".join(_item(more, "") for more in found if more.under and more.under == one.go))
            for one in found
            if one.group == group and not one.under
        )
        if rows:
            said.append(f"<details{shut}><summary>{escape(group)}</summary><ul>{rows}</ul></details>")
    return "".join(said)


def _pages(source: Source, now: float) -> str:
    """What the tour says of each page, so that it is written once."""
    said: dict[str, str] = {}
    for one in items(_off(source)):
        if one.go and not one.under:
            said.setdefault(one.go, one.about)
    return json.dumps(said)


def _start(source: Source, now: float) -> str:
    steps = _steps(source)
    if _done(source):
        return '<ul class="ticks" data-new="no"><li class="yes"><b>Your first ticket is finished</b></li></ul>'
    rows = "".join(
        f'<li class="{"yes" if ok else "no"}"><b>{what}</b>{"" if ok else f"<p>{how}</p>"}</li>'
        for what, ok, how in steps
    )
    return (
        '<h3>Your First Ticket</h3><ul class="ticks"'
        f' data-new="{"no" if steps[2][1] else "yes"}">{rows}</ul>{GOOD_TICKET}'
    )


LEARN = (
    "<p>Once a repo is set up, an agent can also learn it: how your team uses tickets and MRs, how the repos depend on"
    " each other, what must run, how to measure and show a change, and what you need to see in an MR. Later tickets"
    " then follow that. Refresh it when the repo has changed a lot.</p>"
)


def _parts(repo: onboard.Repo) -> str:
    missing = repo.missing
    parts = "".join(
        f'<li class="{"no" if part in missing else "yes"}">{part.name}{f": {part.why}" if part in missing else ""}</li>'
        for part in onboard.PARTS
        if missing is not None and not (repo.branch_only and part.name == "Agent instructions")
    )
    return f'<ul class="ticks">{parts}</ul>'


def _learn(repo: onboard.Repo, learner: str) -> str:
    if learner:
        return f"<p>{escape(learner)} {'refreshes what was learned' if repo.learned else 'learns it'}.</p>"
    word = "Refresh What Was Learned" if repo.learned else "Learn This Repo"
    return f'<button type="button" data-learn="{escape(repo.name)}">{word}</button>'


def _repo(branches: list[onboard.Repo], under_way: str, learner: str, short: bool) -> str:
    """One repo, with what each of its branches lacks."""
    repo = branches[0]
    name = escape(repo.name)
    ready = all(one.ready for one in branches)
    if short and ready and not any(one.missing for one in branches):
        return (
            f"<li><b>{name}</b>"
            f" <span>{'Ready, Learned' if repo.learned else 'Ready'}</span><div>{_learn(repo, learner)}</div></li>"
        )
    if repo.branch:
        parts = "".join(
            f"<h4>{escape(one.branch)}</h4>"
            + (_parts(one) if one.missing is not None else "<p>Nobody could look at this branch here.</p>")
            for one in branches
        )
    else:
        parts = _parts(repo)

    def pick(word: str) -> str:
        return f'<button type="button" data-setup="{name}">{word}</button>'

    more = ""
    if ready:
        said = "Ready, Learned" if repo.learned else "Ready"
        if any(one.missing for one in branches):
            more = "<p>Make tickets for the rest too. Agents work better with them.</p>"
        more += f"{pick('Pick Branches')} {_learn(repo, learner)}"
    elif under_way:
        said, more = "Being Set Up", f"<p>{escape(under_way)} does it.</p>"
    else:
        unknown = all(one.missing is None for one in branches)
        said = "Not Looked At" if unknown else "Needs Setup"
        note = "It isn't cloned here, so its files are unknown. " if unknown else ""
        where = " It is branch-only, so the files go into the factory's own repo." if repo.branch_only else ""
        more = f"<p>{note}An agent adds what the factory needs, in an MR that you merge.{where}</p>"
        more += pick("Make Setup Ticket")
    return f"<li><b>{name}</b> <span>{said}</span>{parts}{more}</li>"


def _repos(source: Source, now: float) -> str:
    waiting = {one["title"]: one["key"] for one in read_up_next(source.state)["tickets"]}
    working = set(tracked(source.state))
    titles = waiting | {title: key for key, (title, _) in names_of(source.state).items() if key in working}
    found: dict[str, list[onboard.Repo]] = {}
    for one in onboard.look(load_config(source.config), source.tickets.parent):
        found.setdefault(one.name, []).append(one)
    short = _done(source)
    learners = learning.learned_by(titles.items())
    rows = "".join(
        _repo(listed, titles.get(onboard.title(name), ""), learners.get(name, ""), short)
        for name, listed in found.items()
    )
    return f'{LEARN if any(branches[0].ready for branches in found.values()) else ""}<ul class="repos">{rows}</ul>'


TAB = Tab(
    group=FOOT,
    place=92,
    name="start",
    title="Getting Started",
    icon='<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',
    view=_start,
    views={"start-repos": _repos, "start-can": _can, "start-tour": _pages},
    keys={"start": {"T": "Starts the tour"}, EVERYWHERE: {"J, K": "Goes forward or back in the tour"}},
    style="""
#start { max-width: 680px; }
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
.tab#start h4 { margin: 8px 0 2px; font-size: 13px; overflow-wrap: anywhere; }
dialog.setting-up { width: min(640px, 94vw); }
dialog.setting-up ul { margin: 0; padding: 0; list-style: none; }
dialog.setting-up .branches > li { padding: 8px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
dialog.setting-up label { display: flex; gap: 8px; align-items: center; margin: 0; }
dialog.setting-up label input { width: auto; flex: none; }
dialog.setting-up label small { color: var(--dim); }
dialog.setting-up .also { align-items: start; margin: 12px 0; }
dialog.setting-up .also small { display: block; }
dialog.setting-up .lacks { padding-left: 26px; color: var(--dim); }
dialog.setting-up .lacks li::before { display: inline-block; width: 18px; }
dialog.setting-up .lacks .no::before { content: "\\25CB"; color: var(--orange); }
dialog.setting-up .lacks .yes::before { content: "\\2713"; color: var(--green); }
.tab#start summary { cursor: pointer; font-weight: 600; margin: 8px 0; }
.tab#start .can li div { display: flex; gap: 12px; align-items: start; justify-content: space-between; margin: 6px 0; }
.tab#start .can li ul { padding-left: 20px; }
.tab#start .can b { color: var(--ink); }
.tab#start .safe { margin: 20px 0; padding: 12px 16px; background: var(--card); border: 1px solid var(--line);
  border-radius: 8px; }
.tab#start .safe h3 { margin-top: 0; }
.tab#start .safe .calls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin: 10px 0 0; }
.tab#start .safe .calls > * { margin: 0; }
.tab#start .safe .calls > [hidden], .tab#start .safe [role=status]:empty { display: none; }
.tab#start .safe a { padding: 6px 14px; border: 1px solid var(--blue); border-radius: 6px; color: var(--ink);
  font-weight: 600; text-decoration: none; }
.tab#start .safe .on { color: var(--ink); }
.tab#start .safe .on::before { content: ""; display: inline-block; width: 8px; height: 8px; margin-right: 8px;
  border-radius: 50%; background: var(--green); }
.welcome { display: flex; gap: 12px; align-items: center; margin: 0 0 16px; padding: 10px 14px;
  border: 1px solid var(--blue); border-radius: 8px; }
.welcome[hidden] { display: none; }
.welcome span { flex: 1; }
.tour { position: fixed; z-index: 4; bottom: 20px; left: 50%; transform: translateX(-50%); box-sizing: border-box;
  width: min(640px, 94vw); padding: 14px 18px; background: var(--card); border: 2px solid var(--blue);
  border-radius: 10px; box-shadow: 0 10px 40px rgb(0 0 0 / .5); }
.tour h2 { margin: 0 0 4px; padding: 0; border: 0; font-size: 16px; }
.tour p { margin: 0 0 12px; }
.tour div { display: flex; gap: 8px; align-items: center; }
.tour div span { margin-right: auto; color: var(--dim); }
.tour div { flex-wrap: wrap; }
.tour div select { width: auto; }
body.practising > header .tour { bottom: 44px; }
dialog .tour { position: static; flex: none; transform: none; width: auto; margin: 12px; box-shadow: none; }
header .tour.goal { top: 50%; bottom: auto; transform: translate(-50%, -50%); padding: 22px 26px; }
.tour.goal h2 { margin-bottom: 8px; font-size: 20px; }
body.practising > header .tour.goal { bottom: auto; }
.toured { outline: 3px solid var(--blue); outline-offset: 5px; border-radius: 4px; }
nav.toured { outline-offset: -3px; }
""",
    dialogs="""
<dialog id="setup-pick" class="small setting-up" closedby="none" tabindex="-1"><div class="bar"><h2>Set Up</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><form><p>Pick the branches that get work. An agent opens one MR into each that lacks the files.</p>
<ul class="branches"></ul><p role="status"></p>
<label class="also"><input type="checkbox"><span>Also Learn This Repo <small>Takes longer. The agent studies how your
team uses tickets and MRs, and how to check and show a change here, and tries it on past ones.</small></span></label>
<p class="calls"><button data-hot="M">Make Setup Ticket</button></p></form></div>
</dialog>
<dialog id="learn-pick" class="small setting-up" closedby="none" tabindex="-1"><div class="bar"><h2>Learn</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><form><p></p>
<ul class="branches"></ul><p role="status"></p>
<p class="calls"><button data-hot="M">Make Learning Ticket</button></p></form></div>
</dialog>
""",
    body="""
<p>You write tickets and merge. In between, an agent plans, builds, tests and opens the merge
request (MR), and asks you when it can't decide something itself.</p>
<p class="go"><button type="button" data-tour data-hot="T">Take the Tour</button>
<button type="button" data-over hidden>Start Over</button></p>
<div class="found steps"></div>
<div class="safe"><h3>Try It Safely</h3><p>A second board with made-up tickets. Nothing on it is real, and it stops by
itself after 20 minutes.</p>
<p class="on" hidden></p>
<p class="calls"><button type="button" data-practice="start">Start Practice Board</button>
<a target="_blank" rel="noreferrer" hidden>Open Practice Board</a>
<button type="button" data-practice="stop" hidden>Stop It</button></p><p role="status"></p></div>
<h3>What You Can Do</h3><div class="can"></div>
<div class="mine"><h3>Your Repos</h3><p role="status"></p><div class="all"></div></div>
""",
    script="""
const page = document.querySelector("#start"), mine = page.querySelector(".mine"), all = mine.querySelector(".all");
const can = page.querySelector(".can"), safe = page.querySelector(".safe"), over = page.querySelector("[data-over]");
const take = page.querySelector("[data-tour]"), keys = document.querySelector("#keys");

const stop = (group, page, name, more = "", at = "", needs = "") => ({group, page, name, more,
  at: at || `nav [data-page=${page}], [id=${page}] .bar h2`, needs: needs || `nav [data-page=${page}]`});
const TOUR = [
  {group: "The Goal", page: "", name: "What This Is For", at: "", needs: "nav", more: "The goal is to turn ready "
    + "tickets into tested, reviewed merge requests (MRs), while people keep the decisions. You say what should "
    + "change. An agent plans, builds and tests it, and a second one reviews it. You answer questions, approve hard "
    + "plans and merge. The factory never merges or closes a ticket."},
  stop("Dashboard", "board", "Dashboard", "", "nav [data-page=board], main"),
  stop("Dashboard", "board", "Needs You", "This is the only column you have to watch. An agent asked something, wants "
    + "a plan approved, or has an MR ready for you to merge.", "main > section"),
  stop("Dashboard", "board", "A Card", "Click a card, or use the arrow keys, to select it. Type an answer in its box "
    + "and press Enter.", "main article"),
  stop("Dashboard", "board", "May Be Stuck", "A card gets a dashed outline when nothing has moved for too long, and "
    + "says what you can do. May Be Stuck in Settings says how long that is.",
    "main article[data-stalled], nav [data-page=board]"),
  stop("Dashboard", "board", "Agents Working", "The top of the page says how many tickets you have claimed, and how "
    + "many agents work right now. A claimed ticket without an agent waits for you, for CI or for its turn.",
    "#claimed, #at-work"),
  stop("Dashboard", "board", "View Full Context", "A card's View Full Context opens this: the plan, which model did "
    + "which step, and the whole conversation. Reply or approve at the bottom. View Changes lets you comment on lines "
    + "of the diff. Open Terminal shows the agent's own conversation in the page, so you can work with it yourself. If "
    + "you do that during a review, the review starts over.",
    "main article"),
  stop("Dashboard", "board", "What Is New", "A number in this panel counts what you haven't read on a page. A click on "
    + "a row marks it read. Mark Unread on the row puts it back.", "nav"),
  stop("Dashboard", "board", "Halt All Tickets", "This stops every agent. Nothing is lost, and the same button starts "
    + "them again. One ticket can be halted on its card.", "#all button"),
  stop("Tickets", "ready", "Up Next"),
  stop("Tickets", "ready", "New Ticket", "Fill in a form to make a ticket without leaving the board.",
    "#ready .new", "#ready .new"),
  stop("Tickets", "ready", "Line Up", "Press Line Up on tickets to have them claimed in turn, as room opens up.",
    "#ready table", "#ready .lined"),
  stop("Tickets", "done", "Completed Tickets"),
  stop("Tickets", "todos", "To-Dos", "Make Ticket gives one to an agent. Mark Complete and Delete open an MR that "
    + "takes it off the list."),
  stop("Tickets", "recurring", "Recurring Tasks"),
  stop("Tickets", "recurring", "Task Ideas", "Ready-made tasks for any repo. Pick one, and Add Task opens already "
    + "filled in. A small tag marks a skill that the factory brings.", "#recurring .ideas", "#recurring .ideas"),
  stop("Planning", "planning", "Plan Work", "New Plan has an agent draft the tickets, their order and the "
    + "architecture. It asks what it can't know, and you can change everything. Until you have "
    + "a plan, both pages show made-up examples."),
  stop("Planning", "execute", "Execute Plan", "Each ticket has the color and the sign of its state, as on the "
    + "Dashboard. Start Plan claims a ticket once the ones it waits for are merged."),
  stop("Monitoring", "environments", "Environment Health"),
  stop("Monitoring", "environments", "Check Operations", "An agent reads the checks and the logs, tells you what is "
    + "wrong, and can suggest a ticket. It changes nothing.", "#environments .ask-ops", "#environments .ask-ops"),
  stop("Monitoring", "fixes", "Suggested Fixes", "Make Ticket first shows open tickets that look like the same "
    + "problem."),
  stop("Monitoring", "environment-settings", "Environment Settings", "Add your environments and their checks "
    + "here."),
  stop("Monitoring", "environment-settings", "Paste Keys", "When a check needs keys, paste the export lines into the "
    + "environment's Paste Keys box. The factory uses them itself: no agent is given them, and the page never shows "
    + "them again. They are kept in memory only, so paste them again after a restart or when the page says they ran "
    + "out.",
    "nav [data-page=environment-settings], #environment-settings [data-env='0'] .keys"),
  stop("Factory Reports", "activity", "Activity"),
  stop("Factory Reports", "timeline", "Timeline"),
  stop("Factory Reports", "performance", "Performance"),
  stop("Factory Reports", "trouble", "Rough Tickets"),
  stop("Settings & Help", "settings", "Settings", "What your team sets is locked here, and says so. MR Template says "
    + "how the agents write their MRs."),
  stop("Settings & Help", "settings", "Set Up With Agent", "An agent looks up what it can, asks how you work and "
    + "proposes the settings, each beside its old value. Nothing is saved until you press Save Settings.",
    "#settings .set-up", "#settings .set-up"),
  stop("Settings & Help", "settings", "Models", "Pick a model for each step of a ticket and rank your models. Pick by "
    + "Difficulty and Save Limits can then choose for you.", "#settings [data-group=Models]"),
  stop("Settings & Help", "settings", "Import Repos", "Beside Repos and Branch Only. Pick repos from a whole group, "
    + "organization or project.", "#settings .import-repos", "#import-repos"),
  stop("Settings & Help", "features", "Pick Features"),
  stop("Settings & Help", "start", "Getting Started", "Come back here for the list of everything, and this tour."),
  stop("Settings & Help", "start", "Your Repos", "This shows what each repo still lacks. Make Setup Ticket has an "
    + "agent add it, on every branch you pick. Once it is set up, Learn This Repo has an agent find out how to check, "
    + "measure and show a change there.", "#start .mine", "#start .mine"),
  stop("Settings & Help", "models", "Model Usage"),
  stop("Settings & Help", "issues", "Factory Issues"),
  stop("Hot Keys and Sidebar", "", "Hot Keys", "This lists the keys for the page you are on. ? opens it.",
    "nav [data-keys]", "nav [data-keys]"),
  stop("Hot Keys and Sidebar", "", "Collapse Sidebar", "This makes the left panel narrow or wide. The last drop-down "
    + "holds Getting Started. That is all.", "nav [data-toggle]", "nav [data-toggle]"),
];

const card = make("aside", {className: "tour", hidden: true, ariaLabel: "Tour"});
const name = make("h2"), text = make("p"), where = make("span");
const jump = make("select", {ariaLabel: "Jump To"});
const back = make("button", {type: "button", textContent: "Back"});
const next = make("button", {type: "button", textContent: "Next"});
const leave = make("button", {type: "button", textContent: "Leave Tour"});
addHot(back, "K");
addHot(next, "J");
text.setAttribute("aria-live", "polite");
card.append(name, text, make("div", {}, where, jump, leave, back, next));
const head = document.querySelector("header");
const OPENS = {
  "View Full Context": ["#context", () => {
    const key = cards.keys().next().value;
    if (key) openContext(key);
  }],
  "Set Up With Agent": ["#setup-chat", () => {
    if (document.body.classList.contains("practising")) document.querySelector("#settings .set-up").click();
  }],
  "Hot Keys": ["#keys", () => popUp(keys)],
};
let at = 0, marking = 0, looks = 0, stops = TOUR, about = {}, inside = null;

const present = () => TOUR.filter((one) => document.querySelector(one.needs));
const kept = () => stops.findIndex((one) => one.name === localStorage.getItem("tour"));

function offer() {
  stops = present();
  const step = kept();
  take.firstChild.textContent = step > 0 ? `Continue the Tour (${step + 1} of ${stops.length})` : "Take the Tour";
  over.hidden = step <= 0;
}
function mark() {
  const wanted = card.hidden || !stops[at].at ? [] : [...document.querySelectorAll(stops[at].at)];
  for (const one of document.querySelectorAll(".toured")) if (!wanted.includes(one)) one.classList.remove("toured");
  for (const one of wanted) one.classList.add("toured");
  const shown = wanted.find((one) => !one.closest("nav") && one.getClientRects().length);
  if (!shown || looks <= 0) return;
  looks -= 1;
  const {top} = shown.getBoundingClientRect(), low = head.getBoundingClientRect().bottom;
  if (top < Math.max(low, 0) || top > innerHeight * 0.55) window.scrollBy(0, top - Math.max(low, 0) - 20);
}
function place(one) {
  goBack();
  const [name, open] = OPENS[one.name] ?? [];
  if (!name) return;
  open();
  const box = document.querySelector(name);
  if (!box?.open) return;
  inside = box;
  box.querySelector(".bar").after(card);
}
function goBack() {
  const box = inside;
  inside = null;
  if (card.parentElement !== head) head.append(card);
  if (box?.open) box.close();
}
function show(step) {
  at = step;
  looks = 3;
  const one = stops[at];
  name.textContent = one.name;
  const known = stops.findIndex((other) => other.page === one.page) === at ? about[one.page] : "";
  text.textContent = [known, one.more].filter(Boolean).join(" ");
  where.textContent = `${at + 1} of ${stops.length}`;
  jump.value = one.group;
  back.hidden = at === 0;
  next.textContent = at === stops.length - 1 ? "Finish" : one.at ? "Next" : "Start Tour";
  card.classList.toggle("goal", !one.at);
  localStorage.setItem("tour", one.name);
  if (one.page) location.hash = one.page;
  place(one);
  mark();
}
function end() {
  card.hidden = true;
  clearInterval(marking);
  mark();
  goBack();
  card.remove();
  offer();
}
async function begin(from) {
  about = JSON.parse(await look("start-tour") ?? "{}");
  stops = present();
  jump.replaceChildren(...[...new Set(stops.map((one) => one.group))].map((group) => make("option",
    {textContent: group})));
  card.hidden = false;
  head.append(card);
  clearInterval(marking);
  marking = setInterval(mark, 500);
  show(Math.max(from, 0));
}
back.addEventListener("click", () => show(at - 1));
next.addEventListener("click", () => {
  if (at < stops.length - 1) return show(at + 1);
  localStorage.removeItem("tour");
  end();
});
jump.addEventListener("change", () => {
  show(stops.findIndex((one) => one.group === jump.value));
  jump.blur();
});
leave.addEventListener("click", end);
for (const [name] of Object.values(OPENS)) {
  const box = document.querySelector(name);
  box?.addEventListener("close", () => { if (box === inside && box.contains(card)) goBack(); });
}
take.addEventListener("click", () => begin(kept()));
over.addEventListener("click", () => begin(0));

function point(wanted) {
  const found = document.querySelector(wanted);
  found.classList.add("toured");
  setTimeout(() => found.classList.remove("toured"), 3000);
}
can.addEventListener("click", (event) => {
  const {go, show: shown} = event.target.dataset;
  if (shown) point(shown);
  else if (go === "keys") popUp(keys);
  else if (go === "context") {
    const key = cards.keys().next().value;
    location.hash = "board";
    if (key) openContext(key);
    else say(document.querySelector("#all"), "Open a ticket's card, then View Full Context. There is no card yet.");
  } else if (go) location.hash = go;
});

function offerPractice(link) {
  const open = safe.querySelector("a");
  open.hidden = !link;
  if (link) open.href = link;
  safe.querySelector("[data-practice=start]").hidden = Boolean(link);
  safe.querySelector("[data-practice=stop]").hidden = !link;
  const on = safe.querySelector(".on");
  on.hidden = !link;
  on.textContent = link ? `The practice board is on, at port ${new URL(link).port}.` : "";
}
async function lookForPractice() {
  try {
    const reply = await fetch("", {method: "POST", body: new URLSearchParams({line: "practice"})});
    if (reply.ok && !sending.has(safe)) offerPractice(await reply.text());
  } catch {
    offerPractice("");
  }
}
async function practise(command) {
  let said = "";
  if (!await call(safe, "", command, (heard) => { said = heard; })) return;
  offerPractice(said);
  say(safe, "");
}
for (const button of safe.querySelectorAll("[data-practice]")) {
  button.addEventListener("click", () => once(safe, () => practise(`practice ${button.dataset.practice}`)));
}

async function loadRepos() {
  all.innerHTML = await look("start-repos") ?? "The board has stopped.";
}
function visit() {
  if (location.hash !== "#start") return;
  say(mine, "");
  if (!all.children.length) all.textContent = "Looking at your repos...";
  loadRepos();
  offer();
  if (!can.children.length) look("start-can").then((found) => { can.innerHTML = found ?? ""; });
  if (!document.body.classList.contains("practising")) lookForPractice();
}
addEventListener("hashchange", visit);
visit();
/* A pick made while an earlier one is still looked at isn't lost: the newest is looked at next. */
function newest(form, look) {
  let next = null;
  return (...asked) => {
    next = asked;
    form.querySelector(".calls button").disabled = true;
    return once(form, async () => {
      while (next) {
        const now = next;
        next = null;
        await look(() => Boolean(next), ...now);
      }
    });
  };
}
const picking = document.querySelector("#setup-pick"), chooser = picking.querySelector("form");
const branches = chooser.querySelector(".branches"), create = chooser.querySelector(".calls button");
let setup = null;

function branchRow(one) {
  const box = make("input", {type: "checkbox", value: one.name, checked: setup.picked.includes(one.name)});
  const label = make("label", {}, box, one.name);
  if (one.default) label.append(make("small", {textContent: "Default"}));
  const row = make("li", {}, label);
  if (one.parts) {
    const lacks = one.parts.map((part) => make("li", {className: part.missing ? "no" : "yes",
      textContent: part.missing ? `${part.name}: ${part.why}` : part.name}));
    if (!lacks.length) lacks.push(make("li", {textContent: "Nobody could look at this branch here."}));
    row.append(make("ul", {className: "lacks"}, ...lacks));
  }
  return row;
}
const also = chooser.querySelector(".also input");
const lookAtBranches = newest(chooser, async (old, repo, picked) => {
  let said = "";
  create.disabled = true;
  const request = JSON.stringify({repo, branches: picked});
  if (!await call(chooser, "", `setup-look ${request}`, (heard) => { said = heard; }) || old()) return;
  setup = JSON.parse(said);
  const at = document.activeElement?.value;
  branches.replaceChildren(...setup.branches.map(branchRow));
  [...branches.querySelectorAll("input")].find((box) => box.value === at)?.focus();
  create.disabled = !setup.text;
  say(chooser, setup.text ? "" : setup.picked.length ? "No picked branch lacks anything." : "Pick a branch.");
});
branches.addEventListener("change", () => lookAtBranches(setup.repo,
  [...branches.querySelectorAll("input:checked")].map((box) => box.value)));
chooser.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!setup?.text) return;
  once(chooser, async () => {
    const {repo, title, text, picked, learning} = setup;
    await makeTicket(picking, chooser, {repo, title, text: also.checked ? text + learning : text, branches: picked});
  });
});
async function makeTicket(box, form, asked) {
  let said = "";
  if (!await call(form, "", `new ${JSON.stringify(asked)}`, (heard) => { said = heard; })) return;
  box.close();
  await renew("ready --now");
  await loadRepos();
  say(mine, said);
}

const learnPick = document.querySelector("#learn-pick"), learner = learnPick.querySelector("form");
const learnable = learner.querySelector(".branches"), learn = learner.querySelector(".calls button");
let lesson = null;

function repoRow(one) {
  const box = make("input", {type: "checkbox", value: one.name, checked: lesson.picked.includes(one.name),
    disabled: !one.ready});
  const label = make("label", {}, box, one.name);
  if (!one.ready || one.learned) label.append(make("small", {textContent: one.ready ? "Learned" : "Set it up first"}));
  return make("li", {}, label);
}
function sayWhich(again) {
  learnPick.querySelector("h2").textContent = again ? "Refresh What Was Learned" : "Learn";
  learner.querySelector("p").textContent = again
    ? "An agent looks at what changed since it learned the repos you pick, corrects what is no longer true, and opens "
      + "an MR into each."
    : "An agent studies the repos you pick, tries what it learns on past changes, and opens an MR into each. Pick the "
      + "ones that use each other together: it then learns that too.";
  learn.firstChild.textContent = again ? "Make Refresh Ticket" : "Make Learning Ticket";
}
const lookAtRepos = newest(learner, async (old, repo, picked) => {
  let said = "";
  learn.disabled = true;
  const request = JSON.stringify({repo, learn: true, repos: picked});
  if (!await call(learner, "", `setup-look ${request}`, (heard) => { said = heard; }) || old()) return;
  lesson = JSON.parse(said);
  const at = document.activeElement?.value;
  learnable.replaceChildren(...lesson.repos.map(repoRow));
  [...learnable.querySelectorAll("input")].find((box) => box.value === at)?.focus();
  learn.disabled = !lesson.text;
  sayWhich(lesson.again);
  say(learner, lesson.text ? "" : "Pick a repo.");
});
learnable.addEventListener("change", () => lookAtRepos(lesson.repo,
  [...learnable.querySelectorAll("input:checked")].map((box) => box.value)));
learner.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!lesson?.text) return;
  once(learner, () => makeTicket(learnPick, learner, {repo: lesson.picked[0], title: lesson.title, text: lesson.text}));
});
all.addEventListener("click", (event) => {
  const known = event.target.dataset.learn;
  if (known) {
    lesson = null;
    learnable.replaceChildren();
    learn.disabled = true;
    sayWhich(event.target.textContent.startsWith("Refresh"));
    popUp(learnPick);
    lookAtRepos(known);
    return;
  }
  const repo = event.target.dataset.setup;
  if (!repo) return;
  setup = null;
  also.checked = false;
  branches.replaceChildren();
  create.disabled = true;
  picking.querySelector("h2").textContent = `Set Up ${repo}`;
  popUp(picking);
  lookAtBranches(repo);
});

(async () => {
  if (location.hash === "#tour") return begin(0);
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
  go.addEventListener("click", () => { hide(); location.hash = "start"; });
  shut.addEventListener("click", hide);
  main.before(line);
  addEventListener("hashchange", () => setTimeout(place));
  place();
})();
""",
)
