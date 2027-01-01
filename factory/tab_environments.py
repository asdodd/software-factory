"The Environment Health page: your test and live environments, their numbers and the last day's changes."

import json
from html import escape

from factory import (
    env_keys,
    environments,
    monitoring,
    monitoring_setup,
    ops,
    recurring,
    sample_environments,
    similar,
    suggestions,
)
from factory.board_tab import MONITORING, Source, Step, Tab, Task, choice
from factory.board_views import link, markdown, talk_html
from factory.config import load_config
from factory.latest import Message, conversation, logs_dir
from factory.monitoring import ORDER, WINDOWS, WORDS, age, ago, how
from factory.probing import BAD

NO_ENVIRONMENT = (
    '<p class="sample"><b>Sample Data</b> No environment is set up yet. Everything here is made up. '
    '<a href="#environment-settings">Environment Settings</a> shows how to add yours.</p>'
)


def _ticket(one: dict) -> str:
    """What New Ticket starts with."""
    return json.dumps({
        "title": f"{one['environment']}: {one['name']}"[:120],
        "repo": one.get("repo", ""),
        "what": (
            f"{one['name']} in {one['environment']} has a problem ({one['check']}).\n\n{one['detail']}"
            + (f"\n\n{one['link']}" if one["link"] else "")
        ),
        "done": f"The Environment Health page shows {one['name']} as OK, and the cause is known.",
    })


def _thing(one: dict) -> str:
    return f"{one['environment']}|{one['check']}|{one['name']}"


def _row(one: dict, now: float, tickets: dict[str, dict]) -> str:
    metrics = "".join(f"<div><b>{value:g}</b> {escape(name)}</div>" for name, value in one["metrics"].items())
    make = ""
    if ticket := tickets.get(_thing(one)):
        make = link(ticket["key"], ticket["url"])
    elif one["status"] == BAD:
        things = escape(json.dumps([_thing(one)]))
        make = f'<button type="button" data-ticket="{escape(_ticket(one))}" data-things="{things}">Make Ticket</button>'
    return (
        f'<tr data-row data-environment="{escape(one["environment"])}" data-status="{one["status"]}"'
        f' data-service="{escape(monitoring.service(one["kind"]))}"><td>{how(one["status"])}</td>'
        f"<td>{link(one['name'], one['link'])}<small>{escape(monitoring.service(one['kind']))}</small></td>"
        f"<td>{escape(one['detail'])}{metrics}</td><td>{age(one['since'], now)}</td><td>{make}</td></tr>"
    )


def _tables(results: list[dict], now: float, tickets: dict[str, dict]) -> str:
    tables = ""
    for name in dict.fromkeys(one["environment"] for one in results):
        mine = [one for one in results if one["environment"] == name]
        mine.sort(key=lambda one: (ORDER.index(one["status"]), one["check"], one["name"]))
        counts = [(sum(one["status"] == status for one in mine), WORDS[status]) for status in ORDER]
        summary = ", ".join(f"{count} {word}" for count, word in counts if count)
        tables += (
            f"<section><h3>{escape(name)}<span>{summary}</span></h3><table><thead><tr><th>State</th><th>What</th>"
            f"<th>Now</th><th>For</th><th></th></tr></thead><tbody>{''.join(_row(one, now, tickets) for one in mine)}"
            "</tbody></table></section>"
        )
    return tables


def _page(
    results: list[dict],
    looks: monitoring.Looks,
    limits: dict[str, dict[str, float]],
    now: float,
    tickets: dict[str, dict],
) -> str:
    return (
        monitoring.cards(results, looks, now)
        + monitoring.changes(results, looks, now)
        + monitoring.charts(results, looks, limits, now)
        + _tables(results, now, tickets)
    )


def _ran_out(source: Source, named: set[str], now: float) -> str:
    found = ""
    for name, held in env_keys.load(source.control).items():
        if not env_keys.holds(held):
            said = "were forgotten at a restart."
        elif env_keys.verdict(held, now) == env_keys.REFUSED:
            said = "ran out, or were refused."
        else:
            continue
        if name in named:
            found += (
                f'<p class="problem ran-out">The keys of {escape(name)} {said} '
                f'<a href="#environment-settings" data-keys-for="{escape(name)}">Paste New Keys</a></p>'
            )
    return found


def _make(suggested: dict, results: list[dict]) -> str:
    things = similar.named_in(f"{suggested['title']}\n{suggested['plan']}", results)
    given = {
        "title": suggested["title"],
        "repo": suggested["repo"],
        "what": suggested["plan"],
        "done": "The cause is fixed, and the logs no longer show it.",
    }
    return (
        f'<div class="suggested"><h4>{escape(suggested["title"])}</h4>{markdown(suggested["plan"])}'
        f'<p><button type="button" data-ticket="{escape(json.dumps(given))}"'
        f' data-things="{escape(json.dumps(things))}">Make Ticket</button></p></div>'
    )


def operations(source: Source, now: float) -> str:
    """The conversation with the agent that checks operations."""
    talk = ops.read(source.state)
    if not talk:
        return '<div class="ops" data-state="none"><p>No check has been asked for yet.</p></div>'
    turns = [(one["who"], Message(one["at"], one["text"])) for one in talk["turns"]]
    steps = [
        (who, message)
        for who, message in conversation(logs_dir(), {"work": talk["session"]})
        if who == ops.AGENT and message.step
    ]
    working = recurring.running(source.state, ops.TASK)
    waiting = ops.waits(talk)
    state = "working" if working else "waiting" if waiting else "done"
    said = {"working": "The agent is at work.", "waiting": "Waiting for a free agent.", "done": "It has answered."}
    results = environments.latest(source.state).get("results", [])
    suggested = "".join(_make(one, results) for one in talk["suggestions"])
    return (
        f'<div class="context ops" data-state="{state}"><p>{said[state]}</p><h3>Conversation</h3>'
        f"{talk_html(tuple(sorted(turns + steps, key=lambda turn: turn[1].at)))}"
        + (f"<h3>Suggested Tickets</h3>{suggested}" if suggested else "")
        + "</div>"
    )


def view(source: Source, now: float) -> str:
    cfg = load_config(source.config)
    try:
        named = environments.checks(cfg)
    except ValueError as e:
        return f'<p class="problem">In {escape(source.config)}, {escape(str(e))}.</p>'
    if not named:
        results, looks = sample_environments.made_up(now)
        return NO_ENVIRONMENT + _page(results, looks, sample_environments.limits(), looks[-1][0], {})
    every = float(environments.settings(cfg)["every_minutes"])
    asked = {check.environment for check in named}
    out = _ran_out(source, asked, now)
    said = environments.latest(source.state)
    if not said:
        return f'{out}<p class="note">The first look has not finished yet.</p>'
    results = [one for one in said["results"] if one["environment"] in asked]
    limits = {f"{check.environment}|{check.name}|{check.name}": dict(check.settings) for check in named}
    late = now - said["at"] > 3 * every * 60
    note = f"Checked {ago(said['at'], now)}, every {every:g} min."
    old = '<p class="problem">That was a long time ago. Check that the factory is running.</p>' if late else ""
    looks = list(environments.history(source.state, now - monitoring.DAY, now))
    tickets = suggestions.open_tickets(source.state, suggestions.read(source.control))
    return f'<p class="note">{note}</p>{old}{out}{_page(results, looks, limits, now, tickets)}'


TAB = Tab(
    group=MONITORING,
    place=5,
    name="environments",
    title="Environment Health",
    icon=(
        '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>'
        '<path d="M6 11h3l2-3.5 2.5 6 1.5-2.5h3"/>'
    ),
    view=view,
    bar=choice(
        "Environment", "E", '<option value="">All Environments</option>', ' data-match="environment"', "field when"
    )
    + choice(
        "State",
        "R",
        '<option value="">Any State</option>'
        + "".join(f'<option value="{status}">{word}</option>' for status, word in WORDS.items()),
        ' data-match="status"',
    )
    + choice("Service", "S", '<option value="">Any Service</option>', ' data-match="service"')
    + choice(
        "Numbers",
        "O",
        "".join(f'<option value="{hours}">{title}</option>' for hours, title in WINDOWS.items()),
        ' data-window-of="environments"',
    )
    + '<button type="button" class="now" data-hot="C" data-label="C" aria-keyshortcuts="C">Check Now</button>'
    + '<form class="ask-ops"><input type="text" aria-label="What to Look For" maxlength="4000" autocomplete="off"'
    ' placeholder="What to look for (optional)"><button class="start-ops" data-hot="A" data-label="A"'
    ' aria-keyshortcuts="A">Check Operations With an Agent</button><button type="button" class="open-ops"'
    ' data-hot="V" data-label="V" aria-keyshortcuts="V">View Conversation</button><span class="missing"></span>'
    '<p role="status"></p></form>',
    views={"operations": operations},
    body=(
        f'<p><button type="button" class="set-up-monitoring" {monitoring_setup.BUTTON} data-hot="K" data-label="K"'
        ' aria-keyshortcuts="K">Set Up Monitoring With Agent</button></p><div class="found"></div>'
    ),
    dialogs="""
<dialog id="operations" class="drawer" tabindex="-1"><div class="bar"><h2>Check of Operations</h2>
<button type="button" class="stop-ops" data-hot="Shift+S">Stop</button>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"></div><form class="bar">
<span class="field"><textarea name="line" rows="3" data-hot="M" enterkeyhint="send" aria-label="Answer the agent"
placeholder="Answer the agent. Enter sends, Shift+Enter starts a new line"></textarea><kbd>M</kbd></span>
<p role="status"></p></form></dialog>
""",
    style="""
#environments .bar .now { white-space: nowrap; }
#environments section { margin-bottom: 18px; }
#environments section:has(table):not(:has(tr[data-row]:not([hidden]))) { display: none; }
#environments h3 { display: flex; gap: 12px; margin: 14px 0 4px; font-size: 15px; }
#environments h3 span, #environments .note, #environments small { color: var(--dim); font-weight: normal; }
#environments h3 span, #environments .note { font-size: 13px; }
#environments table { width: 100%; table-layout: fixed; }
#environments td { overflow-wrap: anywhere; vertical-align: top; }
#environments th:nth-child(1) { width: 110px; }
#environments th:nth-child(2) { width: 24%; }
#environments th:nth-child(4) { width: 80px; }
#environments th:nth-child(5) { width: 120px; }
#environments small { display: block; font-size: 12px; }
#environments .how { font-weight: 600; white-space: nowrap; }
#environments [data-status=bad] .how { color: var(--failed); }
#environments [data-status=warn] .how { color: var(--needs); }
#environments [data-status=ok] .how { color: var(--green); }
#environments [data-status=unknown] .how { color: var(--dim); }
#environments td div { margin-top: 4px; font-size: 13px; }
#environments td button { padding: 4px 10px; font-size: 13px; }
.tab#environments .ask-ops { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; flex: 1 1 100%; }
.tab#environments .ask-ops input { flex: 1 1 220px; min-width: 0; padding: 5px 8px; font: inherit; }
.tab#environments .ask-ops p { margin: 0; flex-basis: 100%; }
.tab#environments .ask-ops .missing { color: var(--dim); font-size: 13px; }
.tab#environments .ran-out { color: var(--failed); font-weight: 600; }
dialog#operations .suggested { margin-bottom: 14px; overflow-wrap: anywhere; }
#environments { --s1: rgb(37 125 224); --s2: rgb(244 114 48); --s3: rgb(0 184 148); }
@media (prefers-color-scheme: dark) { .tab#environments { --s1: rgb(51 140 237); --s2: rgb(231 102 36);
  --s3: rgb(0 168 136); } }
.tab#environments :is(.cards, .charts) { display: grid; gap: 12px; margin-bottom: 18px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); }
.tab#environments :is(article, figure) { min-width: 0; margin: 0; padding: 12px 14px; background: var(--card);
  border: 1px solid var(--line); border-radius: 6px; cursor: auto; box-shadow: none; }
.tab#environments article { border-top: 3px solid var(--state); }
.tab#environments [data-status=bad] { --state: var(--failed); }
.tab#environments [data-status=warn] { --state: var(--needs); }
.tab#environments [data-status=ok] { --state: var(--green); }
.tab#environments :is([data-status=unknown], [data-status=none]) { --state: var(--dim); }
.tab#environments article h3 { justify-content: space-between; margin: 0 0 10px; font-size: 17px; }
.tab#environments article h3 .how { color: var(--state); font-size: 14px; }
.tab#environments .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 14px; padding: 0; list-style: none; }
.tab#environments .chips li { padding: 2px 9px; border: 1px solid var(--line); border-radius: 12px; font-size: 13px; }
.tab#environments .chips span { color: var(--state); }
.tab#environments .day { display: flex; align-items: flex-end; gap: 2px; height: 34px; }
.tab#environments .day i { flex: 1; height: 45%; background: var(--state); border-radius: 2px; opacity: .75; }
.tab#environments .day i[data-status=warn] { height: 72%; opacity: 1; }
.tab#environments .day i[data-status=bad] { height: 100%; opacity: 1; }
.tab#environments .day i[data-status=none] { height: 12%; opacity: .5; }
.tab#environments article p { margin: 6px 0 0; color: var(--dim); font-size: 13px; }
.tab#environments .changes ul { margin: 0; padding: 0; list-style: none; }
.tab#environments .changes li { display: flex; flex-wrap: wrap; gap: 4px 10px; padding: 6px 0;
  border-bottom: 1px solid var(--line); }
.tab#environments .changes time { width: 84px; color: var(--dim); }
.tab#environments .changes .how { width: 92px; color: var(--state); }
.tab#environments .changes small { margin-left: auto; }
.tab#environments:not([data-window="24"]) section[data-window="24"],
.tab#environments[data-window="24"] section[data-window="6"] { display: none; }
.tab#environments figure { position: relative; }
.tab#environments figcaption { font-weight: 600; }
.tab#environments figcaption small { display: inline; margin-left: 6px; }
.tab#environments .legend { display: flex; flex-wrap: wrap; gap: 2px 14px; margin: 4px 0 8px; padding: 0;
  list-style: none; font-size: 13px; }
.tab#environments .legend i { display: inline-block; width: 12px; height: 3px; margin-right: 6px; border-radius: 2px;
  vertical-align: middle; background: var(--s1); }
.tab#environments .legend i.s2 { background: var(--s2); }
.tab#environments .legend i.s3 { background: var(--s3); }
.tab#environments .plot { position: relative; padding-left: 44px; }
.tab#environments .plot > span { position: absolute; left: 0; top: -4px; color: var(--dim); font-size: 12px; }
.tab#environments .plot > span + span { top: auto; bottom: 0; }
.tab#environments .plot svg { display: block; width: 100%; height: 96px; margin: 0; overflow: visible;
  border-bottom: 1px solid var(--line); }
.tab#environments polyline { fill: none; stroke: var(--s1); stroke-width: 2; vector-effect: non-scaling-stroke; }
.tab#environments polyline.s2 { stroke: var(--s2); }
.tab#environments polyline.s3 { stroke: var(--s3); }
.tab#environments .limit { stroke: var(--failed); stroke-width: 1; stroke-dasharray: 4 4; fill: none;
  vector-effect: non-scaling-stroke; }
.tab#environments figure p { display: flex; justify-content: space-between; margin: 4px 0 0 44px; color: var(--dim);
  font-size: 12px; }
.tab#environments .at { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--dim);
  pointer-events: none; }
.tab#environments .at > div { position: absolute; top: -6px; left: 8px; z-index: 1; padding: 6px 10px; font-size: 13px;
  background: var(--bg); border: 1px solid var(--line); border-radius: 6px; white-space: nowrap; }
.tab#environments .at.left > div { left: auto; right: 8px; }
@media (max-width: 700px) {
  .tab#environments thead { display: none; }
  .tab#environments tr { display: block; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .tab#environments tr[hidden] { display: none; }
  .tab#environments td { display: block; padding: 2px 0; border: 0; }
  .tab#environments td:nth-child(4)::before { content: "For "; }
  .tab#environments .changes small { width: 100%; margin: 0; }
}
""",
    script="""
{
  const page = document.querySelector("#environments"), form = document.querySelector("#new-ticket form");
  const ask = page.querySelector(".ask-ops"), what = ask.querySelector("input");
  const start = ask.querySelector(".start-ops"), missing = ask.querySelector(".missing");
  const now = page.querySelector(".now"), span = page.querySelector("[data-window-of]");
  const lists = [...page.querySelectorAll("[data-match=environment], [data-match=service]")];
  const only = () => {
    for (const part of page.querySelectorAll("[data-of]")) {
      part.hidden = Boolean(lists[0].value) && part.dataset.of !== lists[0].value;
    }
  };
  new MutationObserver(() => {
    for (const list of lists) {
      const names = new Set([...page.querySelectorAll("[data-row]")].map((row) => row.dataset[list.dataset.match]));
      if ([...list.options].slice(1).map((one) => one.value).join("\\n") === [...names].join("\\n")) continue;
      const picked = list.value;
      list.replaceChildren(list.options[0], ...[...names].map((name) => new Option(name)));
      list.value = names.has(picked) ? picked : "";
    }
    const real = !page.querySelector(".sample");
    now.hidden = !real;
    for (const button of page.querySelectorAll("[data-ticket]")) button.hidden = !form || !real;
    start.disabled = !real;
    missing.textContent = real ? "" : "Add an environment in Environment Settings first.";
    only();
  }).observe(page.querySelector(".found"), {childList: true});
  page.addEventListener("input", only);
  span.addEventListener("input", () => { page.dataset.window = span.value; });

  const mark = make("div", {className: "at"}, make("div"));
  const leave = () => mark.remove();
  page.addEventListener("pointermove", (event) => {
    const chart = event.target.closest?.("[data-chart]"), plot = chart?.querySelector("svg");
    if (!plot) return leave();
    const {left, width} = plot.getBoundingClientRect(), since = Number(chart.dataset.since);
    const share = Math.min(1, Math.max(0, (event.clientX - left) / width));
    const wanted = since + share * (Number(chart.dataset.until) - since);
    const near = JSON.parse(chart.dataset.chart).map(([name, slot, points]) => [name, slot,
      points.reduce((best, one) => Math.abs(one[0] - wanted) < Math.abs(best[0] - wanted) ? one : best)]);
    const clock = new Date(near[0][2][0] * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    mark.firstChild.replaceChildren(clock, ...near.map(([name, , [, value]]) => make("div", {},
      make("b", {textContent: value.toLocaleString()}), ` ${name}`)));
    mark.classList.toggle("left", share > .6);
    mark.style.left = `calc(44px + (100% - 44px) * ${share})`;
    plot.parentElement.append(mark);
  });
  page.addEventListener("pointerleave", leave);
  now.addEventListener("click", () => once(page, () => call(page, "", "environments")));
  async function makeTicket(given, things) {
    location.hash = "ready";
    ready.querySelector(".new").click();
    for (let i = 0; i < 50 && !form.closest("dialog").open; i++) await new Promise((done) => setTimeout(done, 100));
    for (const [name, value] of Object.entries(JSON.parse(given))) form.elements[name].value = value;
    if (things) form.dataset.suggested = things;
  }
  page.addEventListener("click", (event) => {
    const {ticket: given, things} = event.target.dataset;
    if (given) makeTicket(given, things);
  });

  const talk = document.querySelector("#operations"), said = talk.querySelector(".page");
  const stop = talk.querySelector(".stop-ops"), answer = talk.querySelector("form"), reply = answer.line;
  let shown = null;
  async function draw() {
    const text = await look("operations");
    if (!talk.open || text === null || text === shown) return;
    const atEnd = shown === null || said.scrollHeight - said.scrollTop - said.clientHeight < 40;
    const fresh = document.createElement("template");
    fresh.innerHTML = shown = text;
    const about = fresh.content.firstElementChild.dataset.state;
    fill(said, document.importNode(fresh.content, true));
    drawAll(said);
    stop.disabled = about !== "working" && about !== "waiting";
    reply.disabled = about === "none";
    if (atEnd) said.scrollTop = said.scrollHeight;
  }
  function open() {
    shown = null;
    said.textContent = "Loading...";
    popUp(talk);
    draw();
  }
  const send = (where, wanted) => call(where, "", `ops ${JSON.stringify(wanted)}`);
  ask.addEventListener("submit", (event) => {
    event.preventDefault();
    once(ask, async () => {
      if (await send(ask, {do: "start", text: what.value})) {
        what.value = "";
        open();
      }
    });
  });
  page.querySelector(".open-ops").addEventListener("click", open);
  stop.addEventListener("click", () => once(answer, async () => {
    await send(answer, {do: "stop"});
    draw();
  }));
  reply.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    answer.requestSubmit();
  });
  answer.addEventListener("submit", (event) => {
    event.preventDefault();
    const line = reply.value;
    if (!line.trim()) return;
    once(answer, async () => {
      if (await send(answer, {do: "say", text: line}) && reply.value === line) reply.value = "";
      draw();
    });
  });
  talk.addEventListener("click", (event) => {
    const given = event.target.dataset.ticket;
    if (!given) return;
    talk.close();
    makeTicket(given, event.target.dataset.things);
  });
  talk.addEventListener("keydown", (event) => {
    if (!(event.key in SCROLL) || event.target.matches(TYPING)) return;
    event.preventDefault();
    said.scrollBy({top: SCROLL[event.key]});
  });
  setInterval(() => { if (talk.open) draw(); }, 2000);
}
""",
    keys={
        "environments": {
            "E, R, S, O": "Goes to Environment, State, Service or Numbers",
            "C": "Checks now",
            "K": "Sets up monitoring with an agent, or refreshes what it set up",
            "A": "Has an agent check operations",
            "V": "Shows the conversation with that agent",
            "M": "Answers the agent. Enter sends it",
            "Shift+S": "Stops the agent",
        }
    },
    tour=(
        Step(
            "environments",
            "Environment Health",
            order=10,
            task=Task(
                "Pick a state, such as Problem, to see only those checks.",
                "#environments [aria-label=State]",
                on="change",
            ),
        ),
        Step(
            "environments",
            "Check Operations",
            "An agent reads the checks and the logs, tells you what is wrong, and can suggest a ticket. "
            "It changes nothing.",
            at="#environments .ask-ops",
            needs="#environments .ask-ops",
            order=20,
            task=Task(
                "Type what you would have it look for.",
                "#environments .ask-ops input",
                on="input",
            ),
        ),
    ),
    deeper=(
        Step(
            "environments",
            "The Checks",
            "Each environment lists its checks, with a problem, a warning or OK. Make Ticket turns a "
            "problem into work.",
            at="#environments table",
            order=10,
            task=Task(
                "Pick a service to see its checks.",
                "#environments [aria-label=Service]",
                on="change",
            ),
        ),
        Step(
            "environments",
            "Changes and Numbers",
            "What changed lately and the metrics, side by side, to find what broke it.",
            at="#environments section.changes, #environments section[data-window]",
            order=20,
            task=Task(
                "Show the last day of numbers.",
                "#environments [aria-label=Numbers]",
                on="change",
            ),
        ),
    ),
)
