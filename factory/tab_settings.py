"""The Settings page: see and change how the factory works."""

import json
import os
import shlex
import time
import tomllib
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any

from factory import catalog, found, knobs, monitoring_setup, needed, services, setup_chat, team, team_look
from factory.board_tab import FOOT, Source, Step, Tab, Task
from factory.catalog import Offered
from factory.config import DEFAULT_AGENT, applied, control_folder, derived, load_config, with_standards
from factory.knobs import BRANCHES, CHOICE, COUNT, MODEL, NAMES, NUMBER, RANKING, REPOS, SWITCH, TARGETS, Knob
from factory.setup import Refused


def _move(move: str, shown: str, said: str = "") -> str:
    named = f' aria-label="{said}" title="{said}"' if said else ""
    return f'<button type="button" data-move="{move}"{named} disabled>{shown}</button>'


def _box(side: str, title: str, under: str = "") -> str:
    return (
        f'<div class="side"><h4>{title}</h4><ul role="listbox" aria-label="{title}" data-side="{side}"></ul>'
        f'<div class="order">{under}</div></div>'
    )


def _lines(cfg: dict, value: Any) -> str:
    """A line for each repo, also for one that only uses its default branch."""
    held = value or {}
    names = dict.fromkeys([*cfg.get("scope", {}).get("repos", []), *held])
    return "\n".join(
        f"{name}: {', '.join(services.as_list(held[name]))}" if name in held else f"{name}:" for name in names
    )


def _field(knob: Knob, value: Any, cfg: dict) -> str:
    named = f'name="{knob.name}" aria-label="{escape(knob.title)}" data-kind="{knob.kind}"'
    if knob.kind in (CHOICE, SWITCH):
        choices = {"true": "On", "false": "Off"} if knob.kind == SWITCH else knob.choices
        picked = str(value).lower() if knob.kind == SWITCH else str(value or "")
        if picked not in choices:
            choices = {**choices, picked: picked}
        options = "".join(
            f'<option value="{one}"{" selected" if one == picked else ""}>{escape(said)}</option>'
            for one, said in choices.items()
        )
        return f"<select {named}>{options}</select>"
    if knob.kind == TARGETS:
        return f'<textarea {named} rows="2" spellcheck="false">{escape(_lines(cfg, value))}</textarea>'
    if knob.kind in (NAMES, REPOS, BRANCHES):
        return f'<textarea {named} rows="1" spellcheck="false">{escape(", ".join(map(str, value or [])))}</textarea>'
    if knob.kind in (COUNT, NUMBER):
        step = "1" if knob.kind == COUNT else "any"
        return f'<input type="number" min="{knob.low:g}" step="{step}" {named} value="{escape(str(value))}">'
    if knob.kind == RANKING:
        return (
            f'<textarea hidden {named}>{escape(", ".join(map(str, value or [])))}</textarea>'
            f'<div class="ranking">{_box("imported", "Imported Models")}<div class="moves">'
            f"{_move('add', '<span>&rarr;</span>', 'Move to Your Ranking')}"
            f"{_move('drop', '<span>&larr;</span>', 'Move to Imported Models')}</div>"
            f'{_box("ranked", "Your Ranking", _move("up", "&uarr; Move Up") + _move("down", "&darr; Move Down"))}'
            '<p class="how"><kbd>&uarr;</kbd> <kbd>&darr;</kbd> pick a model. <kbd>&larr;</kbd> <kbd>&rarr;</kbd> move'
            " it to the other box. <kbd>Shift</kbd> with <kbd>&uarr;</kbd> <kbd>&darr;</kbd> ranks it.</p></div>"
        )
    listed = ' list="models-known"' if knob.kind == MODEL else ""
    return (
        f'<input type="text" spellcheck="false" autocomplete="off"{listed} {named} value="{escape(str(value or ""))}">'
    )


@dataclass(frozen=True)
class Looked:
    """What was found, and the accounts skipped as bots'."""

    values: Mapping[str, found.Found] = field(default_factory=dict)
    bots: Mapping[str, str] = field(default_factory=dict)
    models: Sequence[Offered] = ()


SUGGESTED = ("code.kind", "code.url", "tickets.kind", "scope.user", "scope.projects", "supervisor.max_agents")


def _when(at: float) -> str:
    return time.strftime("%b %-d at %H:%M", time.localtime(at))


def _late(one: found.Found) -> str:
    if not one.failed:
        return ""
    kept = f" This was found on {_when(one.at)}." if one.value else ""
    return f" The last look didn't work: {one.failed}.{kept}"


def _use(label: str, to: str, what: str) -> str:
    return f' <button type="button" class="use" data-use="{escape(to)}" aria-label="{escape(what)}">{label}</button>'


def _suggestions(cfg: dict, knob: Knob, looked: Looked) -> list[str]:
    """Lines under a setting's box: what was found, where, and a button for what is only suggested."""
    value, said = knobs.now(cfg, knob, looked.values)
    lines = []
    one = looked.values.get(knob.name)
    if one and knob.name in found.APPLIED and not said and value:
        lines.append(escape(f"Found: {one.source}. Not in factory.toml.{_late(one)}"))
    elif one and knob.name in SUGGESTED and knob.path[-1] not in cfg.get(knob.path[0], {}):
        if one.value:
            to = ", ".join(one.value) if isinstance(one.value, list) else str(one.value)
            lines.append(
                escape(f"Suggested: {knobs.shown(knob, one.value)}, from {one.source}.{_late(one)}")
                + _use("Use", to, f"Use {to} for {knob.title}")
            )
        elif one.failed:
            lines.append(escape(f"Nothing is suggested yet.{_late(one)}"))
    derivable = knob.name in ("scope.repos", "scope.projects") and knob.path[-1] not in cfg.get("scope", {})
    if derivable and knob.path[-1] in derived(cfg):
        where = "[code.projects]" if knob.name == "scope.repos" else "your repos"
        lines.append(escape(f"Found: from {where}. Not in factory.toml."))
    adds = {"scope.repos": "code.projects", "code.branch_only": "code.branch_only"}.get(knob.name)
    if adds and (one := looked.values.get(adds)) and one.value:
        have = list(map(str, value or []))
        held = services.branch_only(cfg) if knob.kind == BRANCHES else have
        new = [f"{n}={p}" for n, p in one.value.items()] if isinstance(one.value, dict) else one.value
        if new := [item for item in new if item.partition("=")[0] not in held]:
            listed = ", ".join(new)
            lines.append(
                escape(f"Suggested: add {listed}, from {one.source}.{_late(one)}")
                + _use("Add", ", ".join([*have, *new]), f"Add {listed} to {knob.title}")
            )
    if knob.kind == RANKING and not value and (order := catalog.suggested(looked.models)):
        lines.append(escape(f"Suggested: {', '.join(order)}.") + _use("Use", ", ".join(order), "Use this ranking"))
    if knob.name == "scope.ignore" and looked.bots:
        for tool in dict.fromkeys(looked.bots.values()):
            names = ", ".join(name for name, at in looked.bots.items() if at == tool)
            lines.append(escape(f"Also skipped: {names}. {tool} marks them as bots."))
    return lines


ORIGINS = {team.TEAM: "Team", team.YOURS: "Yours", team.LOCKED: "Locked"}


@dataclass(frozen=True)
class Teamed:
    """factory.toml as written and the kept team copy, for saying whose value each setting has."""

    person: dict = field(default_factory=dict)
    kept: Mapping[str, Any] = field(default_factory=dict)

    def origin(self, name: str) -> str:
        return team.origin(self.person, self.kept, name) if team.source(self.person) else ""

    def own(self, name: str) -> bool:
        return team.held(self.person, name) is not None


def _row(cfg: dict, knob: Knob, looked: Looked, fixed: frozenset[str], teamed: Teamed) -> str:
    value, _ = knobs.now(cfg, knob, looked.values)
    lines = _suggestions(cfg, knob, looked)
    control = _field(knob, value, cfg)
    held, origin = knob.name in fixed, teamed.origin(knob.name)
    if held:
        lines = ["Locked by your team." if origin == team.TEAM else "Locked. Only factory.toml changes it."]
        if origin == team.TEAM and teamed.own(knob.name):
            lines[0] += " Your own value in factory.toml isn't used."
        control = control.replace(f'name="{knob.name}"', f'name="{knob.name}" disabled')
    under = "".join(f'<p class="looked">{line}</p>' for line in lines)
    whose = f'<small class="origin" data-origin="{origin}">{ORIGINS[origin]}</small>' if origin else ""
    usual = knobs.standard(knob)
    section, _, key = knob.name.rpartition(".")
    tool = knobs.ticket_tool(cfg) if knob.tool == "tickets" else knobs.code_tool(cfg)
    meaning = knob.says.get(tool, knob.meaning)
    find = f"<em{'' if tool in knob.find else ' hidden'}>{escape(knob.find.get(tool, ''))}</em>"
    by = ""
    if knob.find or knob.says:
        each = {one: [knob.says.get(one, knob.meaning), knob.find.get(one, "")] for one in {*knob.find, *knob.says}}
        each[""] = [knob.meaning, ""]
        by = (
            f' data-by="{knob.tool}" data-saved="{escape(tool)}" data-help="{escape(json.dumps(each, sort_keys=True))}"'
        )
    recommended = (
        ""
        if usual is None or knob.kind == RANKING
        else f" <span>Recommended: {escape(knobs.shown(knob, usual))}.</span>"
    )
    form = (
        f'<form novalidate><span class="set">{control}<span>{knob.unit}</span><i class="mark"></i>'
        f'<button hidden>Save</button></span><p class="why"></p><p role="status"></p>{under}</form>'
    )
    said = f'<span class="means">{escape(meaning)}</span>{recommended}{find}'
    cells = (
        f'<td class="wide" colspan="2">{form}<p>{said}</p></td>'
        if knob.kind == RANKING
        else f"<td>{form}</td><td{by}>{said}</td>"
    )
    return (
        f'<tr {"data-row" if knob.when(cfg) else "hidden"} data-name="{knob.name}"{" data-locked" if held else ""}'
        f' tabindex="-1"><td>{escape(knob.title)}{whose}<code>[{section}] {key}</code></td>{cells}</tr>'
    )


def _differs(cfg: dict, knob: Knob) -> bool:
    usual = knobs.standard(knob)
    return usual is not None and usual != knobs.now(cfg, knob)[0]


def _group(
    cfg: dict, title: str, listed: tuple[Knob, ...], first: bool, looked: Looked, fixed: frozenset[str], teamed: Teamed
) -> str:
    differing = sum(_differs(cfg, one) for one in listed if one.when(cfg))
    said = f"{differing} not as recommended" if differing else ""
    rows = "".join(_row(cfg, one, looked, fixed, teamed) for one in listed)
    return (
        f'<section data-group="{title}"><h3><button type="button" class="head" aria-expanded="{str(first).lower()}">'
        f'<i aria-hidden="true"></i><span>{title}</span><em><b class="wrong"></b><span class="differs">{said}</span>'
        f"</em></button></h3><table><tbody>{rows}</tbody></table></section>"
    )


def _suggested(setting: str, looked: Looked) -> str:
    one = looked.values.get(setting)
    if setting not in SUGGESTED or not one or not one.value:
        return ""
    value = ", ".join(one.value) if isinstance(one.value, list) else one.value
    return escape(f" Suggested: {value}, from {one.source}.")


def _missing(cfg: dict, looked: Looked) -> str:
    lacking = needed.missing(with_standards(cfg))
    if not lacking:
        return ""
    rows = "".join(
        f'<li><b>{escape(one["text"])}.</b> {escape(one["fix"])}{_suggested(one["setting"], looked)} '
        f'<a href="#settings" data-setting="{escape(one["setting"])}">Open Setting</a></li>'
        for one in lacking
    )
    return (
        f'<div class="needed"><p>No agent starts and no ticket is claimed until these are set.</p><ul>{rows}</ul></div>'
    )


def _in_the_file(cfg: dict, config: str) -> str:
    """What changes what runs on this computer. It is shown, and only the file changes it."""
    full = with_standards(cfg)
    agent = {**DEFAULT_AGENT, **full.get("agent", {})}
    shown = [
        ("[agent] first", agent["first"]),
        ("[agent] resume", agent["resume"]),
        *(
            (f"[launcher] {verb}", full["launcher"][verb])
            for verb in ("start", "stop", "restart")
            if verb in full["launcher"]
        ),
        ("[supervisor] state_dir", full["supervisor"]["state_dir"]),
    ]
    secrets = [os.environ[name] for name in services.token_names(full) if os.environ.get(name)]
    rows = ""
    for name, value in shown:
        said = shlex.join(map(str, value)) if isinstance(value, list) else str(value)
        for secret in secrets:
            said = said.replace(secret, "[token]")
        rows += f"<dt><code>{name}</code></dt><dd><code>{escape(said)}</code></dd>"
    return (
        f'<div class="filed"><h3>Set in {escape(Path(config).name)}</h3><p class="note">These control what runs on this'
        f" computer. You can only change them in <code>{escape(config)}</code>.</p><dl>{rows}</dl></div>"
    )


def _known(known: catalog.Catalog, now: float) -> str:
    """The models that a box can offer, for the page's own script and the browser's list."""
    options = "".join(
        f'<option value="{escape(one["model"])}" data-efforts="{escape(", ".join(one.get("efforts", [])))}">'
        f'{escape(one["name"])}</option>'
        for one in known["models"]
    )
    return f'<datalist id="models-known">{options}</datalist>'


def _team_block(teamed: Teamed) -> str:
    """Where the team's settings come from, what a new version changed, and what was left out of them."""
    src = team.source(teamed.person)
    if not src:
        return ""
    where = f"{src['file']} in {src['repo']}" if "repo" in src else src["file"]
    kept = teamed.kept if teamed.kept.get("source") == src else {}
    said = f'<p class="note">From <code>{escape(where)}</code>.'
    said += f" Taken up on {_when(kept['at'])}." if kept.get("at") else " Not read yet."
    said += " What your team sets is locked. The rest is yours to set.</p>"
    if why := kept.get("error", "" if kept else "It hasn't been read yet"):
        last = " The last good copy is in use." if kept.get("at") else " No team settings are in use."
        said += f'<p class="broken">The team file can\'t be used: {escape(why.rstrip("."))}.{last}</p>'
    if kept.get("changed"):
        rows = "".join(f"<li>{escape(one)}</li>" for one in kept["changed"])
        said += f'<div class="changed"><p>Changed on {_when(kept["changed_at"])}:</p><ul>{rows}</ul></div>'
    if kept.get("ignored"):
        names = ", ".join(f"<code>{escape(one)}</code>" for one in kept["ignored"])
        said += f'<p class="ignored">Ignored in the team file, as a team doesn\'t share them: {names}.</p>'
    return f'<div class="team"><h3>Team Settings</h3>{said}</div>'


def export_view(source: Source, now: float) -> str:
    try:
        text, left = team_look.export(source.config)
    except (OSError, ValueError, TypeError, AttributeError, Refused) as e:
        return f'<p class="broken">No team file can be written: {escape(str(e))}.</p>'
    if not text:
        return "<p>Nothing is set yet that a team could share.</p>"
    out = ", ".join(map(team_look.title, left))
    note = f'<p class="note">Left out, as a team can\'t use them: {escape(out)}.</p>' if out else ""
    return (
        "<p>Put this file in your team's repo, and name it under <code>[team]</code> in each factory.toml. It holds"
        " what your own factory.toml sets, with no token, no username of yours and no path of this computer. Read it"
        f" before you share it.</p>{note}"
        f"<pre>{escape(text)}</pre>"
    )


def view(source: Source, now: float) -> str:
    with suppress(OSError, ValueError, TypeError, AttributeError):
        team_look.first(source.config)
    person = tomllib.loads(Path(source.config).read_text(encoding="utf-8"))
    cfg = applied(person)
    teamed = Teamed(person, team.read(control_folder(person)))
    loaded = load_config(source.config)
    state_dir = loaded["supervisor"]["state_dir"]
    known = catalog.read(state_dir)
    looked = Looked(found.read(state_dir), found.bots(state_dir), known["models"])
    try:
        fixed, broken = frozenset(knobs.locked_settings(cfg)), ""
    except Refused as e:
        fixed, broken = frozenset(knobs.KNOBS), str(e)
    if unknown := sorted(fixed - set(knobs.KNOBS) - set(team.SHARED)):
        broken = f"[locked] settings names what isn't a setting: {', '.join(unknown)}"
    locks = f'<p class="broken">{escape(broken)}.</p>' if broken else ""
    groups = "".join(
        _group(cfg, title, listed, not at, looked, fixed, teamed)
        for at, (title, listed) in enumerate(knobs.GROUPS)
        if title != "Environments"
    )
    why = setup_chat.problem(loaded)
    agent = f'<p class="agent-problem" data-problem="{escape(why)}">{escape(why)}</p>' if why else ""
    where = (
        f"Saved in <code>{escape(source.config)}</code>. Changes apply at the next look, with no restart. "
        "Keep tokens out of that file. Put them in <code>~/.config/software-factory/env</code>."
    )
    return (
        f"{agent}{_missing(cfg, looked)}{_team_block(teamed)}{locks}<p"
        f' class="note">{where}</p>{_known(known, now)}{groups}{_in_the_file(cfg, source.config)}'
    )


TAB = Tab(
    group=FOOT,
    place=90,
    name="settings",
    title="Settings",
    icon='<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    view=view,
    views={
        "setup-chat": lambda source, now: setup_chat.view(source.config, source.state, now),
        "setup-chat-repos": lambda source, now: setup_chat.view(source.config, source.state, now, "repos"),
        "setup-chat-environments": lambda source, now: setup_chat.view(
            source.config, source.state, now, "environments"
        ),
        "setup-chat-monitoring": lambda source, now: setup_chat.view(source.config, source.state, now, "monitoring"),
        "monitoring-set-up": lambda source, now: "yes" if monitoring_setup.done(source.state) else "",
        "team-export": export_view,
    },
    dialogs="""
<dialog id="setup-chat" class="drawer" tabindex="-1"><div class="bar"><h2>Set Up With Agent</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"></div><form class="bar">
<span class="field"><textarea name="line" rows="3" data-hot="M" enterkeyhint="send"
aria-label="Reply to the agent" placeholder="Answer here. Enter sends. Never type a token."></textarea>
<kbd>M</kbd></span><p role="status"></p><button type="button" class="again" data-hot="Shift+N">Start Over</button>
<button type="button" class="keep" data-hot="Shift+S" hidden>Save Settings</button></form></dialog>
<dialog id="team-export" class="small" tabindex="-1"><div class="bar"><h2>Export Team Settings</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"></div>
<div class="bar"><button type="button" class="download" data-hot="Shift+D">Download File</button></div></dialog>
""",
    style="""
dialog#setup-chat .turn { margin: 0 0 12px; }
@media (max-width: 700px) { dialog#setup-chat form.bar { flex-wrap: wrap; justify-content: flex-end; }
  dialog#setup-chat form.bar [role=status] { flex-basis: 100%; } }
dialog#setup-chat .turn b { font-size: 13px; color: var(--dim); }
dialog#setup-chat :is(.turn p, .proposal p) { margin: 2px 0; overflow-wrap: anywhere; }
dialog#setup-chat .turn[data-who=person] { margin-left: 24px; }
dialog#setup-chat .note { color: var(--dim); font-size: 13px; }
dialog#setup-chat .proposal { margin: 0 0 10px; padding: 8px 12px; border: 1px solid var(--line); border-radius: 8px; }
dialog#setup-chat .proposal h4 { margin: 0 0 4px; }
dialog#setup-chat dl { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 0; }
dialog#setup-chat dt { color: var(--dim); font-size: 12px; }
dialog#setup-chat dd { margin: 0; overflow-wrap: anywhere; }
.tab#settings .agent-problem { color: var(--failed); }
.tab#settings .team { margin: 0 0 12px; padding: 2px 14px; border: 1px solid var(--line); border-radius: 6px;
  overflow-wrap: anywhere; }
.tab#settings .team h3 { margin: 10px 0 0; }
.tab#settings .team .changed ul { padding-left: 18px; }
.tab#settings .origin { display: inline-block; margin-left: 6px; padding: 0 6px; border: 1px solid var(--line);
  border-radius: 8px; color: var(--dim); font-size: 11px; vertical-align: 1px; white-space: nowrap; }
.tab#settings :is([data-origin=team], [data-origin=locked]) { border-color: var(--orange); }
dialog#team-export pre { max-width: 100%; padding: 10px; overflow-x: auto; background: var(--card);
  border-radius: 6px; font: 13px ui-monospace, monospace; }
.tab#settings tr[data-locked] .ranking button { display: none; }
.tab#settings .first { margin-left: auto; }
#settings h3 { margin: 18px 0 4px; font-size: 14px; }
#settings section:not(:has(tr:not([hidden]))) { display: none; }
.tab#settings section h3 { margin: 0; border-bottom: 1px solid var(--line); }
.tab#settings .head { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; width: 100%;
  box-sizing: border-box; padding: 10px 6px; border: 0; background: none; font: inherit; font-weight: 600;
  text-align: left; }
.tab#settings .head:hover { background: var(--card); }
.tab#settings .head i { flex: none; box-sizing: border-box; width: 8px; height: 8px; margin: 0 4px; border: solid;
  border-width: 0 2px 2px 0; transform: rotate(-45deg); transition: transform .2s; }
.tab#settings .head[aria-expanded=true] i { transform: rotate(45deg); }
.tab#settings .head[aria-expanded=true] em { display: none; }
.tab#settings .head em { display: flex; flex-wrap: wrap; gap: 12px; margin-left: auto; color: var(--dim);
  font-size: 13px; font-style: normal; font-weight: 400; }
.tab#settings .head .wrong { color: var(--failed); }
.tab#settings .head .wrong:empty { display: none; }
.tab#settings h3:has([aria-expanded=false]) + table { display: none; }
.tab#settings :is(tr, .head):focus { outline: 2px solid var(--blue); outline-offset: -2px; }
#settings table { width: 100%; table-layout: fixed; }
#settings td { overflow-wrap: anywhere; }
#settings td:nth-child(1) { width: 20%; }
.tab#settings td:nth-child(2) { width: 36%; }
.tab#settings td:nth-child(1) code { display: block; color: var(--dim); font-size: 12px; }
.tab#settings td { vertical-align: top; }
.tab#settings .note code { overflow-wrap: anywhere; }
.tab#settings form { margin: 0; }
.tab#settings .set { display: flex; align-items: center; gap: 8px; }
.tab#settings .set span { flex: none; color: var(--dim); }
.tab#settings .set :is(input, select, textarea) { flex: 1; min-width: 0; padding: 5px 8px; font: inherit; }
.tab#settings .set input[type=number] { flex: 0 1 110px; }
.tab#settings .set textarea { resize: vertical; field-sizing: content; }
.tab#settings .set button { flex: none; padding: 5px 12px; font-size: 13px; }
.tab#settings form p { margin: 2px 0 0; font-size: 13px; }
.tab#settings form p:empty { display: none; }
.tab#settings .mark { flex: none; width: 18px; font-style: normal; font-weight: 700; text-align: center; }
.tab#settings .mark[data-state=good] { color: var(--green); }
.tab#settings .mark[data-state=unsure] { color: var(--orange); }
.tab#settings .mark[data-state=bad], .tab#settings .why[data-state=bad], .tab#settings .broken { color: var(--failed); }
.tab#settings .set:has([data-state=bad]) [name] { border-color: var(--failed); }
.tab#settings .why, .tab#settings .looked { color: var(--dim); overflow-wrap: anywhere; }
.tab#settings .use { margin-left: 6px; padding: 2px 10px; font-size: 13px; }
.tab#settings .sum { margin: 0; color: var(--dim); }
.tab#settings .fix { border-color: var(--failed); }
.tab#settings td:nth-child(3) span:not(.means) { white-space: nowrap; }
.tab#settings td:nth-child(3) em { display: block; margin-top: 4px; font-style: normal; }
.tab#settings td:nth-child(3) em[hidden] { display: none; }
.tab#settings td:nth-child(3) em::before { content: "Where to find it: "; font-weight: 600; }
.tab#settings td.wide { width: auto; }
.tab#settings td.wide .set { max-width: 760px; }
.tab#settings td.wide > p { max-width: 760px; margin: 8px 0 0; color: var(--dim); font-size: 13px; }
.tab#settings .ranking { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); gap: 6px 8px;
  flex: 1; min-width: 0; }
.tab#settings .ranking h4 { margin: 0 0 4px; font-size: 13px; }
.tab#settings .ranking .side { display: flex; flex-direction: column; min-width: 0; }
.tab#settings .ranking ul { flex: 1; min-height: 190px; max-height: 340px; margin: 0; padding: 4px; overflow-y: auto;
  list-style: none; border: 1px solid var(--line); border-radius: 6px; }
.tab#settings .ranking li { display: flex; gap: 6px; padding: 4px 6px; border-radius: 4px; overflow-wrap: anywhere;
  cursor: pointer; }
.tab#settings .ranking li span { flex: 1; min-width: 0; color: inherit; }
.tab#settings .ranking li b { flex: none; min-width: 18px; font-weight: 600; }
.tab#settings .ranking li small { display: block; color: var(--dim); }
.tab#settings .ranking li[aria-selected=true] { background: var(--card); box-shadow: inset 3px 0 var(--blue); }
.tab#settings .ranking li:focus { outline: 2px solid var(--blue); outline-offset: -2px; }
.tab#settings .ranking li.none { color: var(--dim); cursor: default; }
.tab#settings .ranking .moves { display: flex; flex-direction: column; justify-content: center; gap: 6px; }
.tab#settings .ranking .moves span { display: inline-block; }
.tab#settings .ranking .order { display: flex; flex-wrap: wrap; gap: 6px; min-height: 30px; margin-top: 6px; }
.tab#settings .ranking button { padding: 3px 10px; }
.tab#settings .ranking .how { grid-column: 1 / -1; margin: 0; color: var(--dim); }
@media (max-width: 700px) {
  .tab#settings .ranking { grid-template-columns: minmax(0, 1fr); }
  .tab#settings .ranking .moves { flex-direction: row; }
  .tab#settings .ranking .moves span { transform: rotate(90deg); }
}
#settings td:nth-child(3), #settings .note { color: var(--dim); font-size: 13px; }
.tab#settings .needed { margin: 0 0 12px; padding: 4px 14px; border: 1px solid var(--failed); border-radius: 6px; }
.tab#settings .needed ul { padding-left: 18px; }
.tab#settings .needed p { margin: 10px 0 0; }
.tab#settings .filed dl { display: grid; grid-template-columns: auto 1fr; gap: 6px 16px; }
.tab#settings .filed dt { font-weight: 600; }
.tab#settings .filed dd { margin: 0; overflow-wrap: anywhere; }
.tab#settings:has(tr[data-row][hidden]) .filed { display: none; }
@media (max-width: 700px) { .tab#settings .filed dl { grid-template-columns: 1fr; gap: 2px; } }
#settings code { font: 13px ui-monospace, monospace; }
@media (max-width: 700px) {
  .tab#settings tr { display: grid; grid-template-columns: 1fr; padding: 6px 0;
    border-bottom: 1px solid var(--line); }
  .tab#settings tr[hidden] { display: none; }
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
    const field = box(form), {name} = field;
    let said = "";
    if (field.validity.badInput) return judge(field);
    if (!await call(form, "", `settings ${JSON.stringify({[name]: to})}`, (text) => { said = text; })) {
      if (said.startsWith(REFUSED)) {
        say(form, "");
        marks.set(name, {value: field.value, state: "bad", why: said.slice(REFUSED.length)});
        show(field);
      }
      return field.focus();
    }
    typed.delete(name);
    await load();
    const fresh = page.querySelector(`[data-name="${name}"] form`);
    if (!fresh) return;
    say(fresh, said, true);
    const near = ["supervisor.max_agents", "supervisor.max_per_model", "agent.quiet_minutes"];
    if (name === "scope.repos") near.push("code.branch_only");
    if (/^agent\\.(models|choose)\\./.test(name)) near.push("agent.choose.by_difficulty", "agent.choose.by_limits");
    check([box(fresh), ...near.map(fieldOf).filter((field) => field?.closest("[data-row]"))]);
  });

  /* What a setting says follows the tools as picked, saved or not. */
  function follow() {
    const code = fieldOf("code.kind")?.value ?? "";
    const tools = {code, tickets: fieldOf("tickets.kind")?.value || code};
    for (const cell of page.querySelectorAll("td[data-by]")) {
      const tool = tools[cell.dataset.by], help = JSON.parse(cell.dataset.help);
      const [meaning, find] = help[tool] ?? help[""], where = cell.querySelector("em");
      set(cell.querySelector(".means"), "textContent", meaning);
      set(where, "textContent", find);
      set(where, "hidden", !find);
      /* What was found under the box was looked up with the saved tool. */
      for (const line of cell.parentElement.querySelectorAll(".looked")) line.hidden = tool !== cell.dataset.saved;
    }
  }

  /* What a check found for the value a field had then. It is shown while the field still has that value. */
  const REFUSED = "Not done: ", SIGNS = {good: "\u2713", unsure: "!", bad: "\u00d7"};
  const SAYS = {good: "This works", unsure: "Not sure", bad: "This is wrong"};
  const PAUSE_MS = 500, CHECK_MS = 300000;
  const marks = new Map(), sum = page.querySelector(".sum"), fix = page.querySelector(".fix");
  const waiting = new Set();
  let checked = 0, checking = 0, pause = 0, failed = false;
  const fields = () => [...page.querySelectorAll("[data-row] [name]")];
  const fieldOf = (name) => page.querySelector(`[name="${name}"]`);
  const markOf = (field) => {
    const mark = marks.get(field.name);
    return mark?.value === field.value ? mark : null;
  };
  function show(field) {
    const mark = markOf(field), state = mark?.state ?? "", sign = field.form.querySelector(".mark");
    const why = field.form.querySelector(".why");
    set(sign, "textContent", SIGNS[state] ?? "");
    set(sign, "title", SAYS[state] ?? "");
    set(why, "textContent", mark?.why ?? "");
    for (const one of [sign, why]) set(one.dataset, "state", state);
    field.ariaInvalid = String(state === "bad");
    count();
  }
  function count() {
    const states = fields().map((field) => markOf(field)?.state), bad = states.filter((one) => one === "bad").length;
    const unsure = states.filter((one) => one === "unsure").length;
    fix.hidden = !bad;
    if (bad) set(fix, "textContent", `${bad} to Fix`);
    for (const section of groups()) {
      const wrong = [...section.querySelectorAll("[name]")].filter((field) => markOf(field)?.state === "bad").length;
      set(section.querySelector(".wrong"), "textContent", wrong ? `\u00d7 ${wrong} wrong` : "");
    }
    const all = checked && states.every(Boolean);
    set(sum, "textContent", checking ? "Checking..." : failed ? "The check didn't work" : bad || !all ? "" : unsure
      ? `Nothing is wrong. ${unsure} to look at, marked !` : "All of them work");
  }
  async function check(asked) {
    const sent = new Map(asked.filter(Boolean).map((field) => [field.name, field.value]));
    const given = Object.fromEntries(asked.filter(Boolean).map((field) => [field.name, value(field)]));
    checking++;
    count();
    try {
      const line = `settings-check ${JSON.stringify(given)}`;
      const reply = await fetch("", {method: "POST", body: new URLSearchParams({line})});
      if (!reply.ok) throw new Error(reply.status);
      for (const [name, {state, why}] of Object.entries(JSON.parse(await reply.text()))) {
        if (fieldOf(name)?.value === sent.get(name)) marks.set(name, {value: sent.get(name), state, why});
      }
      failed = false;
    } catch {
      failed = true;
    }
    checking--;
    for (const name of sent.keys()) if (fieldOf(name)) show(fieldOf(name));
    count();
  }
  function judge(field) {
    clearTimeout(pause);
    waiting.delete(field.name);
    if (waiting.size) pause = setTimeout(checkWaiting, PAUSE_MS);
    if (field.validity.badInput) {
      marks.set(field.name, {value: field.value, state: "bad", why: "This should be a number."});
      return show(field);
    }
    waiting.add(field.name);
    clearTimeout(pause);
    pause = setTimeout(checkWaiting, PAUSE_MS);
    show(field);
  }
  function checkWaiting() {
    check([...waiting].map(fieldOf));
    waiting.clear();
    fit();
  }
  /* A setting that does nothing beside another one's value is hidden, also while that value isn't saved yet. */
  let fits = 0;
  async function fit() {
    const mine = ++fits, given = Object.fromEntries([...typed.keys()].map((name) => [name, value(fieldOf(name))]));
    const line = `settings-idle ${JSON.stringify(given)}`;
    const reply = await fetch("", {method: "POST", body: new URLSearchParams({line})}).catch(() => null);
    const idle = reply?.ok ? new Set(JSON.parse(await reply.text())) : null;
    if (!idle || mine !== fits) return;
    const turned = [...page.querySelectorAll("tr[data-name]")]
      .filter((row) => row.hasAttribute("data-row") === idle.has(row.dataset.name));
    if (!turned.length) return;
    for (const row of turned) {
      row.toggleAttribute("data-row");
      row.hidden = !row.hasAttribute("data-row");
    }
    tables.find((table) => table.page === page).draw();
    check(turned.filter((row) => !row.hidden).map((row) => row.querySelector("[name]")));
  }
  function checkAll() {
    if (location.hash !== "#settings" || !fields().length || Date.now() - checked < CHECK_MS) return;
    checked = Date.now();
    check(fields());
  }
  window.addEventListener("hashchange", () => {
    if (failed) checked = 0;
    checkAll();
  });
  fix.addEventListener("click", () => {
    const field = fields().find((one) => markOf(one)?.state === "bad");
    if (!field) return;
    turn(field.closest("section"), true);
    field.focus();
  });

  const KEPT = "settings-open", shut = new Set();
  const groups = () => [...page.querySelectorAll("section[data-group]")];
  const searching = () => filter.value.trim() !== "";
  const kept = () => new Set(JSON.parse(localStorage.getItem(KEPT)) ?? [groups()[0]?.dataset.group]);
  const visible = (selector) => [...page.querySelectorAll(selector)].filter((one) => one.getClientRects().length);
  function fold() {
    const open = kept();
    for (const section of groups()) {
      const name = section.dataset.group;
      set(section.querySelector(".head"), "ariaExpanded", String(searching() ? !shut.has(name) : open.has(name)));
    }
  }
  function turn(section, opening) {
    const name = section.dataset.group;
    if (searching()) {
      opening ? shut.delete(name) : shut.add(name);
    } else {
      const open = kept();
      opening ? open.add(name) : open.delete(name);
      localStorage.setItem(KEPT, JSON.stringify([...open]));
    }
    fold();
  }
  filter.addEventListener("input", () => shut.clear());
  for (const kind of ["input", "keyup"]) filter.addEventListener(kind, fold);
  function go(node) {
    if (!node) return;
    node.focus();
    bringIntoView(node);
  }
  /* The ranking is a hidden box with names and commas, so that saving and checking treat it like any other. */
  const names = (field) => field.value.split(",").map((one) => one.trim()).filter(Boolean);
  let picked = "";
  const option = (ranking, model) => [...ranking.querySelectorAll("[role=option]")]
    .find((one) => one.dataset.model === model);
  function choose(field) {
    const ranking = field.form.querySelector(".ranking"), ranked = names(field), at = ranked.indexOf(picked);
    for (const list of ranking.querySelectorAll("ul")) {
      const all = [...list.querySelectorAll("[role=option]")];
      const reached = all.find((one) => one.dataset.model === picked) ?? all[0];
      for (const one of all) {
        one.tabIndex = one === reached ? 0 : -1;
        one.setAttribute("aria-selected", String(one.dataset.model === picked));
      }
    }
    const can = {add: at < 0 && Boolean(option(ranking, picked)), drop: at >= 0, up: at > 0,
      down: at >= 0 && at < ranked.length - 1};
    for (const button of ranking.querySelectorAll("button")) button.disabled = !can[button.dataset.move];
  }
  function rank(field) {
    const ranking = field.form.querySelector(".ranking"), ranked = names(field);
    const known = new Map([...page.querySelectorAll("#models-known option")].map((one) => [one.value, one]));
    const had = ranking.contains(document.activeElement) ? document.activeElement : null;
    const row = (model, place) => {
      const line = make("li", {role: "option"}), what = make("span"), efforts = known.get(model)?.dataset.efforts;
      line.dataset.model = model;
      if (place) line.append(make("b", {textContent: place}));
      what.append(model);
      if (efforts) what.append(make("small", {textContent: `Efforts: ${efforts}`}));
      line.append(what);
      return line;
    };
    const fill = (side, rows) => ranking.querySelector(`[data-side=${side}]`).replaceChildren(
      ...rows.length ? rows : [make("li", {className: "none", role: "presentation", textContent: "No models here."})]);
    fill("imported", [...known.keys()].filter((one) => !ranked.includes(one)).map((model) => row(model, 0)));
    fill("ranked", ranked.map((model, i) => row(model, i + 1)));
    choose(field);
    if (had && (!had.isConnected || had.disabled)) option(ranking, picked)?.focus();
  }
  function move(field, how) {
    if (field.disabled) return;
    const ranked = names(field), at = ranked.indexOf(picked);
    if (how === "add" && at < 0) ranked.push(picked);
    else if (how === "drop" && at >= 0) ranked.splice(at, 1);
    else if (how === "up" && at > 0) ranked.splice(at - 1, 2, picked, ranked[at - 1]);
    else if (how === "down" && at >= 0 && at < ranked.length - 1) ranked.splice(at, 2, ranked[at + 1], picked);
    else return;
    field.value = ranked.join(", ");
    rank(field);
    field.dispatchEvent(new Event("input", {bubbles: true}));
  }
  function pick(event) {
    const one = event.target.closest(".ranking [role=option]");
    if (!one) return;
    picked = one.dataset.model;
    choose(box(one.closest("form")));
    if (event.type === "click") one.focus();
  }
  page.addEventListener("focusin", pick);
  page.addEventListener("click", (event) => {
    pick(event);
    const button = event.target.closest(".ranking button");
    if (button) move(box(button.form), button.dataset.move);
  });
  page.addEventListener("keydown", (event) => {
    const one = event.target.closest(".ranking [role=option]");
    if (!one || event.ctrlKey || event.metaKey || event.altKey) return;
    const side = one.parentNode.dataset.side, field = box(one.closest("form"));
    const step = {ArrowUp: "up", ArrowDown: "down"}[event.key];
    if (step && event.shiftKey) {
      if (side === "ranked") move(field, step);
    } else if (step) {
      (step === "up" ? one.previousElementSibling : one.nextElementSibling)?.focus();
    } else if (event.key === "Enter") {
      move(field, side === "ranked" ? "drop" : "add");
    } else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      if ((event.key === "ArrowRight") === (side === "imported")) move(field, side === "ranked" ? "drop" : "add");
    } else {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
  });
  const importing = page.querySelector(".import-models");
  importing.addEventListener("click", () => once(importing.form, async () => {
    if (await call(importing.form, "", "models")) await load();
  }));
  const chat = document.querySelector("#setup-chat"), talk = chat.querySelector("form");
  const words = talk.querySelector("textarea"), keep = talk.querySelector(".keep");
  const opener = page.querySelector(".set-up"), label = opener.querySelector(".said");
  let drawn = "", watching = 0;
  let topic = "settings";
  const TITLES = {settings: "Save Settings", repos: "Save Repos", environments: "Save Environments",
    monitoring: "Install and Save"};
  const ask = (request) => call(talk, "", `setup-chat ${JSON.stringify({...request, topic})}`);
  async function drawChat() {
    const asked = topic, text = await look(asked === "settings" ? "setup-chat" : `setup-chat-${asked}`);
    if (asked !== topic) return;
    if (!chat.open || text === null || text === drawn) return;
    const body = chat.querySelector(".page"), atEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
    drawn = text;
    const fresh = document.createElement("template");
    fresh.innerHTML = text;
    fill(body, document.importNode(fresh.content, true));
    drawAll(body);
    keep.hidden = !Number(body.querySelector(".setup-talk")?.dataset.proposals);
    if (atEnd) body.scrollTop = body.scrollHeight;
  }
  async function followChat() {
    const mine = ++watching;
    while (chat.open && mine === watching) {
      await drawChat();
      await new Promise((done) => setTimeout(done, 1000));
    }
  }
  const tell = (request, done = () => {}) => once(talk, async () => {
    if (await ask(request)) done();
    await drawChat();
  });
  look("monitoring-set-up").then((done) => {
    if (!done) return;
    for (const button of document.querySelectorAll("[data-ask-agent=monitoring]")) {
      button.firstChild.textContent = "Refresh Setup";
    }
  });
  document.addEventListener("click", (event) => {
    const asked = event.target.closest("[data-ask-agent]");
    if (!asked) return;
    topic = asked.dataset.askAgent;
    chat.dataset.key = `SETUP-${topic}`;
    keep.firstChild.textContent = TITLES[topic];
    for (const open of document.querySelectorAll("dialog[open]")) open.close();
    drawn = "";
    say(talk, "");
    chat.querySelector(".page").textContent = "Looking up what can be found...";
    popUp(chat);
    once(talk, () => ask({act: "open"})).then(followChat);
  });
  const exporting = document.querySelector("#team-export"), download = exporting.querySelector(".download");
  page.querySelector(".export").addEventListener("click", async () => {
    const body = exporting.querySelector(".page");
    body.textContent = "Writing the file...";
    download.hidden = true;
    popUp(exporting);
    const text = await look("team-export");
    if (text === null) return;
    body.innerHTML = text;
    download.hidden = !body.querySelector("pre");
  });
  download.addEventListener("click", () => {
    const file = new Blob([exporting.querySelector("pre").textContent], {type: "application/toml"});
    const link = make("a", {href: URL.createObjectURL(file), download: "team.toml"});
    link.click();
    URL.revokeObjectURL(link.href);
  });
  talk.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = words.value.trim();
    if (text) tell({act: "say", text}, () => { if (words.value.trim() === text) words.value = ""; });
  });
  words.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    talk.requestSubmit();
  });
  talk.querySelector(".again").addEventListener("click", (event) => {
    if (sure(event.currentTarget, "Start Over")) tell({act: "again"});
  });
  chat.addEventListener("click", (event) => { if (event.target.closest("[data-retry]")) tell({act: "open"}); });
  keep.addEventListener("click", () => once(talk, async () => {
    const seen = chat.querySelector(".setup-talk")?.dataset.seen;
    const saved = await ask({act: "save", seen});
    if (saved && topic === "monitoring") return location.reload();
    if (saved) await load();
    await drawChat();
  }));
  new MutationObserver(() => {
    const why = page.querySelector("[data-problem]")?.dataset.problem ?? "";
    set(label, "textContent", why ? "Agent Not Ready" : "Set Up With Agent");
    set(opener, "title", why);
  }).observe(page.querySelector(".found"), {childList: true});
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
    fold();
    for (const field of page.querySelectorAll("[data-kind=ranking]")) rank(field);
    fields().forEach(show);
    follow();
    if (typed.size) fit();
    checkAll();
  }).observe(page.querySelector(".found"), {childList: true});
  const load = () => tables.find((table) => table.page === page).load();
  page.addEventListener("input", (event) => {
    const field = event.target.closest("[name]");
    if (!field) return;
    mark(field);
    marks.delete(field.name);
    judge(field);
    if (field.tagName === "SELECT") {
      follow();
      fit();
    }
  });
  page.addEventListener("click", (event) => {
    const use = event.target.closest(".use");
    if (use) save(use.closest("form"), use.dataset.use);
  });
  page.addEventListener("submit", (event) => { event.preventDefault(); save(event.target, value(box(event.target))); });
  let wanted = "";
  function reveal() {
    const field = wanted && fieldOf(wanted);
    if (!field || page.hidden) return;
    wanted = "";
    turn(field.closest("section"), true);
    field.focus();
    bringIntoView(field.closest("[data-row]"));
  }
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-setting]");
    if (!link) return;
    event.preventDefault();
    wanted = link.dataset.setting;
    for (const open of document.querySelectorAll("dialog[open]")) open.close();
    if (location.hash !== "#settings") location.hash = "settings";
    reveal();
  });
  window.addEventListener("hashchange", () => setTimeout(reveal));
  new MutationObserver(reveal).observe(page.querySelector(".found"), {childList: true});
  page.addEventListener("click", (event) => {
    const head = event.target.closest(".head");
    if (!head) return;
    const section = head.closest("section"), opening = head.ariaExpanded !== "true";
    turn(section, opening);
    if (opening) go([...section.querySelectorAll("[data-row]")].find((row) => !row.hidden));
  });
  page.addEventListener("keydown", (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return;
    const at = event.target, row = at.closest("[data-row]"), stop = at.matches(".head, [data-row]");
    if (event.key === "Escape" && (stop || row)) {
      event.preventDefault();
      event.stopPropagation();
      if (row) go(at === row ? row.closest("section").querySelector(".head") : row);
    } else if (event.key === "Enter" && at === row) {
      event.preventDefault();
      row.querySelector("[name]").focus();
    } else if (stop && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
      event.preventDefault();
      const all = visible(".head, [data-row]");
      go(all[all.indexOf(at) + (event.key === "ArrowDown" ? 1 : -1)]);
    }
  });
  page.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || !event.target.matches("textarea, input")) return;
    event.preventDefault();
    event.target.form.requestSubmit();
  });
  page.querySelector(".first").addEventListener("click", () => {
    const head = visible(".head")[0];
    if (!visible("[data-row] [name]").length && head) turn(head.closest("section"), true);
    visible("[data-row] [name]")[0]?.focus();
  });
}
""",
    bar=(
        '<p class="sum" aria-live="polite"></p><button type="button" class="fix" hidden>To Fix</button><button'
        ' type="button" class="set-up" data-ask-agent="settings" data-hot="K"><span class="said">Set Up With'
        ' Agent</span></button><button type="button" class="export" data-hot="T">Export Team Settings</button><form'
        ' class="imports"><button type="button" class="import-models" data-hot="M">Import Models</button><p'
        ' role="status"></p></form><button type="button" class="first" data-hot="E" data-label="E"'
        ' aria-keyshortcuts="E">Edit</button>'
    ),
    keys={
        "settings": {
            "K": "Sets up with an agent: it asks, and you save what it proposes",
            "M": "Asks your tool which models you have",
            "T": "Writes a team file from your settings",
            "E": "Edits the first setting. Tab goes on, Enter saves",
            "Arrow keys": "Moves through settings. Enter goes in, Esc goes back",
        }
    },
    tour=(
        Step(
            "settings",
            "Settings",
            "What your team sets is locked here, and says so. MR Template says how the agents write their MRs.",
            order=10,
            task=Task(
                "Click a group's name to fold it open or shut. Nothing is saved until you press its button.",
                "#settings button.head",
            ),
        ),
        Step(
            "settings",
            "Set Up With Agent",
            "An agent looks up what it can, asks how you work and proposes the settings, each beside its "
            "old value. Nothing is saved until you press Save Settings.",
            at="#setup-chat .page, #settings .set-up",
            needs="#settings .set-up",
            order=20,
            opens=("body.practising #settings .set-up",),
            dialog="#setup-chat",
        ),
        Step(
            "settings",
            "Models",
            "Pick a model for each step of a ticket and rank your models. Pick by Difficulty and Save "
            "Limits can then choose for you.",
            at="#settings [data-group=Models]",
            order=30,
            opens=("#settings [data-group=Models] button.head[aria-expanded=false]",),
        ),
    ),
    deeper=(
        Step(
            "settings",
            "Limits",
            "How many tickets and agents at once, and what happens when something fails.",
            at="#settings [data-group=Limits]",
            order=10,
            task=Task(
                "Click Limits to fold it open or shut.",
                "#settings [data-group=Limits] button.head",
            ),
        ),
        Step(
            "settings",
            "Sharing",
            "Export Team Settings makes a file for your team. Import Models brings the models you can use.",
            at="#settings .export, #settings .import-models",
            order=20,
        ),
    ),
)
