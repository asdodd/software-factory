"""The Suggested Fixes page: one suggestion for each environment problem worth a ticket."""

import json
from html import escape

from factory import investigate, monitoring, suggestions
from factory.board_tab import MONITORING, Rising, Source, Step, Tab, Things
from factory.board_views import link, markdown
from factory.looked import looked
from factory.monitoring import ago, long
from factory.suggestions import CLOSE, FIRST, FLAPPING, GROWING, MOST_LISTED, Finding, Suggestion

SAMPLE = (
    '<p class="sample"><b>Sample Data</b> No environment is set up yet. Everything here is made up. '
    'It makes no ticket. <a href="#environment-settings">Environment Settings</a> shows how to add yours.</p>'
)


def _number(one: Finding) -> str:
    if not one.number:
        return ""
    side = "below" if one.number.below else "above"
    return f"{one.number.label} is {one.number.value:g}. The limit is {side} {one.number.limit:g}."


def _often(one: Suggestion, now: float) -> str:
    first = one.first
    since = f"Since {ago(one.since, now)}."
    if first.what == FLAPPING:
        return f"{since} Went down {max(member.times for member in one.members)} times in the last day."
    if first.what == GROWING and first.number:
        return f"At this rate it reaches its limit in about {long(first.number.days_left * monitoring.DAY)}."
    if first.what == CLOSE:
        return f"Near its limit for {long(now - one.since)}."
    times = max(member.times for member in one.members)
    return f"{since} Went down {times} times in the history that is kept." if times > 1 else since


def _done(one: Finding) -> str:
    where = f"{one.name} in {one.environment}"
    if one.what == FLAPPING:
        return f"Environment Health shows {where} as OK, and What Changed shows no new problem with it for a day."
    if one.what in (CLOSE, GROWING) and one.number:
        side = "above" if one.number.below else "below"
        edge = one.number.limit / suggestions.NEAR if one.number.below else one.number.limit * suggestions.NEAR
        return f"On Environment Health, {one.number.label} of {where} stays {side} {edge:g} for a day."
    return f"Environment Health shows {where} as OK."


def _ticket(one: Suggestion, now: float) -> str:
    """What New Ticket starts with."""
    some = one.members[:MOST_LISTED]
    evidence = "\n".join(
        " ".join(filter(None, [f"- {member.name}:", member.detail[:400], _number(member), member.link]))
        for member in some
    )
    return json.dumps({
        "things": one.things,
        "fields": {
            "title": one.title[:120],
            "repo": one.repo,
            "what": (
                f"{one.title}. {_often(one, now)}\n\nEvidence, also on the Environment Health page:\n{evidence}\n\n"
                f"Look first: {FIRST[one.first.what]}"
            ),
            "done": "\n".join(map(_done, some)),
        },
    })


def _card(one: Suggestion, now: float, calls: str, more: str = "") -> str:
    evidence = "".join(
        f"<li>{link(member.name, member.link)} {escape(' '.join(filter(None, [member.detail, _number(member)])))}</li>"
        for member in one.members[:MOST_LISTED]
    )
    return (
        f'<li data-row data-id="{one.id}" data-thing="{one.id}" data-things="{escape(json.dumps(one.things))}">'
        f"<h3>{markdown(one.title, 'bdi', inline=True)}<span>{escape(monitoring.service(one.first.kind))}</span></h3>"
        f"<p>{escape(_often(one, now))}</p><ul>{evidence}</ul>"
        f'<p><b>Look first:</b> {FIRST[one.first.what]} <a href="#environments">Environment Health</a></p>'
        f'{more}<div class="calls">{calls}</div></li>'
    )


def _version(one: Finding) -> str:
    """Changes when it gets worse, or came back. The start of a flapping or slow problem moves by itself."""
    if one.what in (FLAPPING, CLOSE):
        return one.what
    return f"{one.what} {int(one.broke if one.what == GROWING else one.since)}"


def _parts(one: Finding) -> dict[str, str | Rising]:
    """What makes it worse than when it was read, as `suggestions.is_hidden` tells it."""
    found: dict[str, str | Rising] = {one.thing: _version(one)}
    if one.what == FLAPPING:
        found[f"{one.thing}|times"] = Rising(one.times)
    elif one.number:
        found[f"{one.thing}|close"] = Rising(one.number.close, suggestions.MUCH_CLOSER)
    return found


def things(source: Source, now: float) -> Things | None:
    """Sample data lists nothing real, and neither do environments never looked at. None while the last results
    of looked-at ones can't be told, so that what was read is kept."""
    results, looks, limits, made_up = suggestions.gather(source.config, now)
    if made_up:
        return {}
    if not results:
        return None if looks else {}
    found = suggestions.listed(
        suggestions.findings(results, looks, limits, now), source.state, suggestions.read(source.control)
    )
    shown = [*found.fresh, *(one for one, _ in found.ticketed)]
    return {one.id: {part: v for member in one.members for part, v in _parts(member).items()} for one in shown}


CHECKED = (
    '<div class="note asks">These come from the last looks at your environments. No model is used, and nobody reads '
    'your code for them. <button type="button" data-ops hidden>Have an Agent Look for Causes</button></div>'
)


def view(source: Source, now: float) -> str:
    try:
        results, looks, limits, made_up = suggestions.gather(source.config, now)
    except ValueError as e:
        return f'<p class="problem">In {escape(source.config)}, {escape(str(e))}.</p>'
    if not results:
        return '<p class="note">The first look has not finished yet.</p>'
    at = looks[-1][0] if made_up and looks else now
    kept = suggestions.read(source.control)
    found = suggestions.listed(suggestions.findings(results, looks, limits, at), source.state, kept)
    fresh = "".join(
        _card(
            one,
            at,
            (
                ""
                if made_up
                else (
                    f'<button type="button" data-ticket="{escape(_ticket(one, at))}" data-key="Shift+M">Make'
                    ' Ticket</button><button type="button" data-hide data-key="Shift+N">Not Now</button>'
                    + looked(source.state, investigate.FIX + one.id, "data-look", "in your repos")
                )
            ),
        )
        for one in found.fresh
    )
    ticketed = "".join(
        _card(one, at, "", f"<p><b>Ticket:</b> {link(ticket['key'], ticket['url'])} is open.</p>")
        for one, ticket in found.ticketed
    )
    hidden = "".join(
        _card(one, at, '<button type="button" data-show data-key="Shift+S">Show Again</button>') for one in found.hidden
    )
    nothing = "" if fresh or ticketed else '<p class="note">Nothing needs a ticket.</p>'
    none_hidden = "" if hidden else '<p class="note">Nothing is hidden.</p>'
    return (
        (SAMPLE if made_up else CHECKED)
        + f'<div class="shown">{nothing}<ul class="cards">{fresh}{ticketed}</ul></div>'
        + f'<div class="put-away" data-count="{len(found.hidden)}">{none_hidden}<ul class="cards">{hidden}</ul></div>'
    )


TAB = Tab(
    group=MONITORING,
    place=6,
    name="fixes",
    title="Suggested Fixes",
    icon='<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9V15h7v-1.1A6 6 0 0 0 12 3z"/>',
    view=view,
    things=things,
    bar=(
        '<button type="button" class="hidden-ones when" data-hot="H" data-label="H" aria-keyshortcuts="H" hidden>'
        "Show Hidden</button>"
    ),
    style="""
#fixes .cards { margin: 0; padding: 0; list-style: none; }
#fixes .cards > li { margin-bottom: 10px; padding: 12px 14px; background: var(--card); border: 1px solid var(--line);
  border-radius: 6px; overflow-wrap: anywhere; }
#fixes .cards > li[aria-selected=true] { outline: 2px solid var(--ink); outline-offset: -2px; }
#fixes h3 { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 0 0 4px; font-size: 15px; }
#fixes h3 span { margin-left: auto; color: var(--dim); font-size: 13px; font-weight: normal; }
#fixes p { margin: 4px 0; }
#fixes ul ul { margin: 6px 0; padding-left: 18px; font-size: 13px; }
#fixes .note { color: var(--dim); font-size: 13px; }
.tab#fixes .asks { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; margin-bottom: 10px; }
.tab#fixes .asks button { margin: 0; padding: 4px 12px; }
#fixes .calls { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0 0; }
#fixes .calls:empty { display: none; }
#fixes .calls button { margin: 0; padding: 4px 12px; font-size: 13px; }
#fixes:not([data-view=hidden]) .put-away, #fixes[data-view=hidden] .shown { display: none; }
""",
    script="""
{
  const page = document.querySelector("#fixes"), form = document.querySelector("#new-ticket form");
  const toggle = page.querySelector(".hidden-ones"), found = page.querySelector(".found");
  const idea = [...document.querySelectorAll("#ideas [data-idea]")]
    .find((one) => one.textContent === "Check Operations");
  let chosen = "";
  const cards = () => [...found.querySelectorAll("li[data-row]")].filter((one) => one.getClientRects().length);
  const select = (card) => {
    for (const one of found.querySelectorAll("li[data-row]")) {
      one.setAttribute("aria-selected", String(one === card));
      for (const button of one.querySelectorAll("[data-key]")) {
        if (one === card) addHot(button, button.dataset.key);
        else for (const name of ["data-hot", "data-label", "aria-keyshortcuts"]) button.removeAttribute(name);
      }
    }
    chosen = card?.dataset.id ?? "";
  };
  const draw = () => {
    const count = Number(found.querySelector(".put-away")?.dataset.count ?? 0);
    const putAway = page.dataset.view === "hidden";
    toggle.textContent = putAway ? "Show Suggestions" : `Show Hidden (${count})`;
    toggle.hidden = !putAway && !count;
    for (const button of found.querySelectorAll("[data-ticket]")) button.hidden = !form;
    for (const button of found.querySelectorAll("[data-ops]")) button.hidden = !idea;
    select(cards().find((one) => one.dataset.id === chosen) ?? cards()[0]);
    const all = found.querySelectorAll(`${putAway ? ".put-away" : ".shown"} li[data-row]`).length;
    page.querySelector(".count").textContent = all ? `${cards().length} of ${all}` : "";
  };
  new MutationObserver(draw).observe(found, {childList: true});
  page.addEventListener("input", () => setTimeout(draw));
  toggle.addEventListener("click", () => {
    page.dataset.view = page.dataset.view === "hidden" ? "" : "hidden";
    draw();
  });
  document.addEventListener("keydown", (event) => {
    if (page.hidden || !["ArrowUp", "ArrowDown"].includes(event.key) || document.querySelector("dialog[open]")
      || event.target.closest?.("[data-choosing], input, select, textarea")) return;
    const all = cards(), at = all.findIndex((one) => one.dataset.id === chosen);
    const next = all[at + (event.key === "ArrowDown" ? 1 : -1)];
    if (!next) return;
    event.preventDefault();
    select(next);
    bringIntoView(next);
  });
  page.addEventListener("click", async (event) => {
    if (event.target.dataset.ops !== undefined) {
      location.hash = "recurring";
      await loadTables();
      return idea.click();
    }
    const card = event.target.closest("li[data-row]");
    if (!card) return;
    select(card);
    const {ticket} = event.target.dataset, act = ["hide", "show", "look"].find((one) => one in event.target.dataset);
    if (act) {
      const asked = {do: act, things: JSON.parse(card.dataset.things)};
      once(page, async () => { if (await call(page, "", `suggest ${JSON.stringify(asked)}`)) await loadTables(); });
    }
    if (!ticket) return;
    const {things, fields} = JSON.parse(ticket);
    location.hash = "ready";
    ready.querySelector(".new").click();
    for (let i = 0; i < 50 && !form.closest("dialog").open; i++) await new Promise((done) => setTimeout(done, 100));
    for (const [name, value] of Object.entries(fields)) form.elements[name].value = value;
    form.dataset.suggested = JSON.stringify(things);
  });
}
""",
    keys={
        "fixes": {
            "Arrow keys": "Moves between suggestions",
            "Shift+M, Shift+N, Shift+S": "Makes a ticket, hides it, or unhides it",
            "H": "Shows hidden ones, or goes back",
        }
    },
    tour=(
        Step(
            "fixes",
            "Suggested Fixes",
            "Make Ticket first shows open tickets that look like the same problem.",
        ),
    ),
    deeper=(
        Step(
            "fixes",
            "Acting on a Fix",
            "Not Now hides a suggestion, and Investigate With an Agent looks for the cause before any change.",
            at="#fixes li[data-row]",
        ),
    ),
)
