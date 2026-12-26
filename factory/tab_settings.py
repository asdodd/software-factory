"""The Settings page: what the factory goes by, in plain words, and a way to change it."""

import tomllib
from html import escape
from pathlib import Path
from typing import Any

from factory import environments, knobs
from factory.board_tab import FOOT, Source, Tab
from factory.knobs import CHOICE, COUNT, NAMES, NUMBER, REPOS, SWITCH, Knob
from factory.probing import probes


def _field(knob: Knob, value: Any) -> str:
    named = f'name="{knob.name}" aria-label="{escape(knob.title)}" data-kind="{knob.kind}"'
    if knob.kind in (CHOICE, SWITCH):
        choices = {"true": "On", "false": "Off"} if knob.kind == SWITCH else knob.choices
        picked = str(value).lower() if knob.kind == SWITCH else str(value)
        options = "".join(
            f'<option value="{one}"{" selected" if one == picked else ""}>{escape(said)}</option>'
            for one, said in choices.items()
        )
        return f"<select {named}>{options}</select>"
    if knob.kind in (NAMES, REPOS):
        return f'<textarea {named} rows="1" spellcheck="false">{escape(", ".join(map(str, value or [])))}</textarea>'
    if knob.kind in (COUNT, NUMBER):
        step = "1" if knob.kind == COUNT else "any"
        return f'<input type="number" min="{knob.low:g}" step="{step}" {named} value="{escape(str(value))}">'
    return f'<input type="text" spellcheck="false" {named} value="{escape(str(value or ""))}">'


def _row(cfg: dict, knob: Knob) -> str:
    value, given = knobs.now(cfg, knob)
    usual = knobs.standard(knob)
    back = ""
    if given and usual is not None and usual != value:
        back = f'<button type="button" class="back">Back to {escape(knobs.shown(knob, usual))}</button>'
    section, _, key = knob.name.rpartition(".")
    return (
        f'<tr data-row data-name="{knob.name}"><td>{escape(knob.title)}</td><td><form><span class="set">'
        f"{_field(knob, value)}<span>{knob.unit}</span><button hidden>Save</button></span>{back}"
        f'<p role="status"></p></form></td><td>{escape(knob.meaning)}</td><td><code>[{section}] {key}</code></td></tr>'
    )


def _environments(cfg: dict) -> str:
    """Which are watched, or how to add the first. Their commands stay out: this page can't change them."""
    try:
        named = environments.checks(cfg)
    except ValueError as e:
        return f'<p class="note">{escape(str(e))}</p>'
    if named:
        listed = ""
        for name in dict.fromkeys(check.environment for check in named):
            checks = ", ".join(escape(check.name) for check in named if check.environment == name)
            listed += f"<dt>{escape(name)}</dt><dd>{checks}</dd>"
        return f'<dl>{listed}</dl><p class="note">They are under <code>[[environments.list]]</code> in that file.</p>'
    kinds = "".join(
        f"<dt><code>{escape(kind)}</code></dt><dd>{escape((probe.__doc__ or '').strip())}</dd>"
        for kind, probe in sorted(probes().items())
    )
    return (
        "<p>None is set up yet, so Monitoring shows sample data. Add yours to that file, like"
        f" this:</p><pre>{escape(environments.SAMPLE)}</pre><details><summary>The Kinds of"
        f" Check</summary><dl>{kinds}</dl></details>"
    )


def view(source: Source, now: float) -> str:
    cfg = tomllib.loads(Path(source.config).read_text(encoding="utf-8"))
    groups = "".join(
        f"<section><h3>{title}</h3><table><tbody>{''.join(_row(cfg, one) for one in listed)}</tbody></table></section>"
        for title, listed in knobs.GROUPS
    )
    where = (
        f"Kept in <code>{escape(source.config)}</code>. A change counts from the next look, without a restart. "
        "Which tools and commands are used is asked by <code>python3 -m factory setup</code>."
    )
    watched = f'<div class="watched"><h3>Environments to Watch</h3>{_environments(cfg)}</div>'
    return f'<p class="note">{where}</p>{groups}{watched}'


TAB = Tab(
    group=FOOT,
    place=90,
    name="settings",
    title="Settings",
    icon='<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    view=view,
    style="""
.tab#settings .first { margin-left: auto; }
#settings h3 { margin: 18px 0 4px; font-size: 14px; }
#settings section:not(:has(tr:not([hidden]))) { display: none; }
#settings table { width: 100%; table-layout: fixed; }
#settings td { overflow-wrap: anywhere; }
#settings td:nth-child(1) { width: 18%; }
.tab#settings td:nth-child(2) { width: 34%; }
.tab#settings td { vertical-align: top; }
.tab#settings .note code { overflow-wrap: anywhere; }
.tab#settings form { margin: 0; }
.tab#settings .set { display: flex; align-items: center; gap: 8px; }
.tab#settings .set span { flex: none; color: var(--dim); }
.tab#settings .set :is(input, select, textarea) { flex: 1; min-width: 0; padding: 5px 8px; font: inherit; }
.tab#settings .set input[type=number] { flex: 0 1 110px; }
.tab#settings .set textarea { resize: vertical; field-sizing: content; }
.tab#settings .set button, .tab#settings .back { flex: none; padding: 5px 12px; font-size: 13px; }
.tab#settings .back { margin-top: 4px; padding: 2px 8px; border-color: transparent; color: var(--dim); }
.tab#settings form p { margin: 2px 0 0; font-size: 13px; }
.tab#settings form p:empty { display: none; }
.tab#settings td:nth-child(4) { width: 20%; }
#settings td:nth-child(n+3), #settings .note { color: var(--dim); font-size: 13px; }
.tab#settings:has(tr[hidden]) .watched { display: none; }
.watched dl { display: grid; grid-template-columns: auto 1fr; gap: 6px 16px; }
.watched dt { font-weight: 600; }
.watched dd { margin: 0; overflow-wrap: anywhere; }
.watched pre { padding: 12px 14px; overflow-x: auto; background: var(--card); border: 1px solid var(--line);
  border-radius: 6px; font: 13px/1.5 ui-monospace, monospace; }
#settings code { font: 13px ui-monospace, monospace; }
@media (max-width: 700px) {
  .tab#settings tr { display: grid; grid-template-columns: 1fr; padding: 6px 0;
    border-bottom: 1px solid var(--line); }
  .tab#settings tr[hidden], #settings td:nth-child(4) { display: none; }
  .tab#settings td { width: auto !important; padding: 2px 0; border: 0; }
  .tab#settings td:nth-child(2) { grid-row: 2; grid-column: 1 / -1; }
  .tab#settings td:nth-child(3) { grid-column: 1 / -1; }
}
""",
    script="""
{
  const page = document.querySelector("#settings");
  const box = (form) => form.querySelector("[name]");
  const value = (field) => field.dataset.kind === "switch" ? field.value === "true" : field.value.trim();
  const was = (field) => field.tagName === "SELECT" ? [...field.options].find((one) => one.defaultSelected).value
    : field.defaultValue;
  const save = (form, to) => once(form, async () => {
    const field = box(form), name = field.name;
    if (!await call(form, "", `settings ${JSON.stringify({[name]: to})}`)) return field.focus();
    const said = form.querySelector("[role=status]").textContent;
    typed.delete(name);
    await load();
    const fresh = page.querySelector(`[data-name="${name}"] form`);
    if (fresh) say(fresh, said, true);
  });
  const typed = new Map();
  const mark = (field) => {
    const changed = field.value !== was(field);
    field.form.querySelector(".set button").hidden = !changed;
    changed ? typed.set(field.name, field.value) : typed.delete(field.name);
  };
  new MutationObserver(() => {
    for (const [name, text] of [...typed]) {
      const field = page.querySelector(`[name="${name}"]`);
      if (!field) continue;
      field.value = text;
      mark(field);
    }
  }).observe(page.querySelector(".found"), {childList: true});
  const load = () => tables.find((table) => table.page === page).load();
  page.addEventListener("input", (event) => {
    const field = event.target.closest("[name]");
    if (field) mark(field);
  });
  page.addEventListener("submit", (event) => { event.preventDefault(); save(event.target, value(box(event.target))); });
  page.addEventListener("click", (event) => {
    if (event.target.matches(".back")) save(event.target.form, null);
  });
  page.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || !event.target.matches("textarea, input")) return;
    event.preventDefault();
    event.target.form.requestSubmit();
  });
  page.querySelector(".first").addEventListener("click", () => {
    [...page.querySelectorAll("[data-row]:not([hidden]) [name]")][0]?.focus();
  });
}
""",
    bar='<button type="button" class="first" data-hot="E" data-label="E" aria-keyshortcuts="E">Edit</button>',
    keys={"settings": {"E": "Edit the first setting shown. Tab goes to the next, and Enter saves"}},
)
