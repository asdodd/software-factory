"""The Environments page: how your test and live environments are, and their numbers over the last day."""

import json
from html import escape

from factory import environments
from factory.board_tab import Source, Tab, choice
from factory.board_views import link
from factory.config import load_config
from factory.probing import BAD, OK, UNKNOWN, WARN, probes

DAY, JUST_NOW = 86400, "just now"
WORDS = {BAD: "Problem", UNKNOWN: "Can't Tell", WARN: "Warning", OK: "OK"}
SIGNS = {BAD: "\u25a0", UNKNOWN: "?", WARN: "\u25b2", OK: "\u25cf"}
WIDE, HIGH, POINTS = 140, 28, 96
SAMPLE = """[environments]
every_minutes = 5

[[environments.list]]
name = "Test"
defaults = { region = "us-east-1", profile = "test" }

[[environments.list.checks]]
kind = "aws-alarms"

[[environments.list.checks]]
kind = "web"
name = "Portal answers"
url = "https://test.example.com/health"
"""


def _ago(at: float, now: float) -> str:
    minutes = max(0, round((now - at) / 60))
    if minutes < 1:
        return JUST_NOW
    if minutes < 90:
        return f"{minutes} min"
    return f"{round(minutes / 60)} h" if minutes < 48 * 60 else f"{round(minutes / 1440)} days"


def _line(name: str, points: list[tuple[float, float]], now: float) -> str:
    """The numbers of the last day as a small line, with the lowest and highest in its title."""
    points = points[:: max(1, len(points) // POINTS)] + points[-1:]
    if len(points) < 3:
        return ""
    low, high = min(value for _, value in points), max(value for _, value in points)
    start = min(at for at, _ in points)
    spot = [
        (
            3 + (WIDE - 6) * (at - start) / max(1, now - start),
            HIGH - 4 - (HIGH - 8) * (value - low) / ((high - low) or 1),
        )
        for at, value in points
    ]
    drawn = " ".join(f"{x:.1f},{y:.1f}" for x, y in spot)
    x, y = spot[-1]
    title = f"{name}: from {low:g} to {high:g} in the last {_ago(start, now)}"
    return (
        f'<svg viewBox="0 0 {WIDE} {HIGH}" role="img" aria-label="{escape(title)}"><title>{escape(title)}</title>'
        f'<polyline points="{drawn}"/><circle cx="{x:.1f}" cy="{y:.1f}" r="3"/></svg>'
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
        "done": f"The Environments page shows {one['name']} as OK, and the cause is known.",
    })


def _row(one: dict, numbers: dict[str, list[tuple[float, float]]], now: float) -> str:
    metrics = "".join(
        f"<div><b>{value:g}</b> {escape(name)}{_line(name, numbers.get(name, []), now)}</div>"
        for name, value in one["metrics"].items()
    )
    make = (
        f'<button type="button" data-ticket="{escape(_ticket(one))}">Make Ticket</button>'
        if one["status"] == BAD
        else ""
    )
    return (
        f'<tr data-row data-environment="{escape(one["environment"])}" data-status="{one["status"]}">'
        f'<td><span class="how">{SIGNS[one["status"]]} {WORDS[one["status"]]}</span></td>'
        f"<td>{link(one['name'], one['link'])}<small>{escape(one['check'])}</small></td>"
        f"<td>{escape(one['detail'])}{metrics}</td><td>{_ago(one['since'], now)}</td><td>{make}</td></tr>"
    )


def _numbers(source: Source, now: float) -> dict[str, dict[str, list[tuple[float, float]]]]:
    found: dict[str, dict[str, list[tuple[float, float]]]] = {}
    for at, of in environments.history(source.state, now - DAY, now):
        for name, (_, metrics) in of.items():
            for label, value in metrics.items():
                found.setdefault(name, {}).setdefault(label, []).append((at, value))
    return found


def _setup() -> str:
    kinds = "".join(
        f"<dt><code>{escape(kind)}</code></dt><dd>{escape((probe.__doc__ or '').strip())}</dd>"
        for kind, probe in sorted(probes().items())
    )
    return (
        "<p>No environment is set up yet. Add them to <code>factory.toml</code>, like this:</p>"
        f"<pre>{escape(SAMPLE)}</pre><p>The kinds of check there are:</p><dl>{kinds}</dl>"
    )


def view(source: Source, now: float) -> str:
    cfg = load_config(source.config)
    try:
        named = environments.checks(cfg)
    except ValueError as e:
        return f'<p class="problem">In {escape(source.config)}, {escape(str(e))}.</p>'
    if not named:
        return _setup()
    every = float(environments.settings(cfg)["every_minutes"])
    said = environments.latest(source.state)
    if not said:
        return '<p class="note">The first look has not finished yet.</p>'
    numbers, results = _numbers(source, now), said["results"]
    asked = {check.environment for check in named}
    tables = ""
    for name in dict.fromkeys(one["environment"] for one in results if one["environment"] in asked):
        mine = [one for one in results if one["environment"] == name]
        mine.sort(key=lambda one: (environments.ORDER.index(one["status"]), one["check"], one["name"]))
        counts = [(sum(one["status"] == status for one in mine), WORDS[status]) for status in environments.ORDER]
        summary = ", ".join(f"{count} {word}" for count, word in counts if count)
        rows = "".join(_row(one, numbers.get(f"{name}|{one['check']}|{one['name']}", {}), now) for one in mine)
        tables += (
            f"<section><h3>{escape(name)}<span>{summary}</span></h3><table><thead><tr><th>State</th><th>What</th>"
            f"<th>Now, and the Last Day</th><th>For</th><th></th></tr></thead><tbody>{rows}</tbody></table></section>"
        )
    late = now - said["at"] > 3 * every * 60
    ago = _ago(said["at"], now)
    note = f"Checked {ago}{'' if ago == JUST_NOW else ' ago'}, every {every:g} min."
    old = '<p class="problem">That is long ago: is the factory running?</p>' if late else ""
    return f'<p class="note">{note}</p>{old}{tables}'


TAB = Tab(
    place=7,
    name="environments",
    title="Environments",
    icon=(
        '<rect x="4" y="4" width="16" height="6" rx="1"/><rect x="4" y="14" width="16" height="6" rx="1"/>'
        '<path d="M8 7h0M8 17h0M12 7h5M12 17h5"/>'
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
    + '<button type="button" class="now" data-hot="C" data-label="C" aria-keyshortcuts="C">Check Now</button>',
    style="""
#environments .bar .now { white-space: nowrap; }
#environments section { margin-bottom: 18px; }
#environments section:not(:has(tr[data-row]:not([hidden]))) { display: none; }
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
#environments td div { display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
  margin-top: 4px; font-size: 13px; }
#environments svg { width: 140px; height: 28px; margin-left: 4px; }
#environments polyline { fill: none; stroke: var(--blue); stroke-width: 2; stroke-linejoin: round; }
#environments circle { fill: var(--blue); }
#environments td button { padding: 4px 10px; font-size: 13px; }
#environments pre { padding: 12px 14px; overflow-x: auto; background: var(--card); border: 1px solid var(--line);
  border-radius: 6px; font: 13px/1.5 ui-monospace, monospace; }
#environments dl { display: grid; grid-template-columns: auto 1fr; gap: 6px 16px; }
#environments dd { margin: 0; }
@media (max-width: 700px) {
  .tab#environments thead { display: none; }
  .tab#environments tr { display: block; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .tab#environments tr[hidden] { display: none; }
  .tab#environments td { display: block; padding: 2px 0; border: 0; }
  .tab#environments td:nth-child(4)::before { content: "For "; }
  #environments dl { grid-template-columns: 1fr; }
}
""",
    script="""
{
  const page = document.querySelector("#environments"), form = document.querySelector("#new-ticket form");
  const places = page.querySelector("[data-match=environment]"), now = page.querySelector(".now");
  new MutationObserver(() => {
    const names = new Set([...page.querySelectorAll("[data-row]")].map((row) => row.dataset.environment));
    if ([...places.options].slice(1).map((one) => one.value).join("\\n") !== [...names].join("\\n")) {
      const picked = places.value;
      places.replaceChildren(places.options[0], ...[...names].map((name) => new Option(name)));
      places.value = names.has(picked) ? picked : "";
    }
    for (const button of page.querySelectorAll("[data-ticket]")) button.hidden = !form;
  }).observe(page.querySelector(".found"), {childList: true});
  now.addEventListener("click", () => once(page, () => call(page, "", "environments")));
  page.addEventListener("click", async (event) => {
    const given = event.target.dataset.ticket;
    if (!given) return;
    location.hash = "ready";
    ready.querySelector(".new").click();
    for (let i = 0; i < 50 && !form.closest("dialog").open; i++) await new Promise((done) => setTimeout(done, 100));
    for (const [name, value] of Object.entries(JSON.parse(given))) form.elements[name].value = value;
  });
}
""",
    keys={"environments": {"E, R, C": "Go to the Environment or State drop-down, or Check Now"}},
)
