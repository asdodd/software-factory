"""Environments to Watch on Settings: add, change and remove them and their checks, each tried as it is typed."""

import tomllib
from html import escape
from pathlib import Path
from typing import Any

from factory import environment_edit, environments
from factory.board_tab import OTHER_PAGES, Extra, Source
from factory.probing import NAMES, PAIRS, Field, probes


def _said(field: Field, value: Any) -> str:
    """A value of the file, as it is typed."""
    if value is None:
        return ""
    if field.kind == PAIRS and isinstance(value, dict):
        return ", ".join(f"{name}={one}" for name, one in value.items())
    if field.kind == NAMES and isinstance(value, list):
        return ", ".join(map(str, value))
    return str(value)


def _input(field: Field, value: Any, usual: Any = None) -> str:
    title = f"{field.title}, with commas" if field.kind in (NAMES, PAIRS) else field.title
    hint = _said(field, usual) or field.hint
    needed = " data-needed" if field.needed and usual is None else ""
    return (
        f'<label>{escape(title)}<input type="text" spellcheck="false" autocomplete="off" data-field="{field.name}"'
        f' value="{escape(_said(field, value))}" placeholder="{escape(hint)}"{needed}></label>'
    )


def _fields(fields: tuple[Field, ...], check: dict, defaults: dict) -> str:
    """A check's own inputs. The shared ones show what the environment gives, and override it when filled in."""
    named = Field("name", "Name")
    return "".join(_input(one, check.get(one.name), defaults.get(one.name)) for one in (named, *fields))


VERDICT = '<p class="verdict" aria-live="polite"><i class="sign"></i> <span class="why"></span></p>'
STATUS = '<p role="status"></p>'


def _check(number: int, check: dict, defaults: dict) -> str:
    kind = str({**defaults, **check}.get("kind", ""))
    name = str({**defaults, **check}.get("name", kind))
    fields = environment_edit.kinds().get(kind)
    drop = '<button type="button" data-drop="drop">Remove Check</button>'
    if fields is None:
        inside = f'<p class="note">Set in factory.toml. This page can\'t change it.</p><p>{drop}</p>{STATUS}'
    else:
        inside = (
            f'<div class="fields">{_fields(fields, check, defaults)}</div>{VERDICT}'
            f"<p><button>Save Check</button> {drop}</p>{STATUS}"
        )
    return (
        f'<details data-key="check-{number}"><summary><b>{escape(name)}</b> <code>{escape(kind)}</code></summary>'
        f'<form data-do="check" data-check="{number}" data-kind="{escape(kind)}" novalidate>{inside}</form></details>'
    )


def _add_check(defaults: dict) -> str:
    kinds = environment_edit.kinds()
    options = "".join(f"<option>{escape(kind)}</option>" for kind in kinds)
    sets = "".join(
        f'<div data-of="{escape(kind)}" hidden><p'
        f' class="note">{escape(probes()[kind].__doc__ or "")}</p><div'
        f' class="fields">{_fields(fields, {}, defaults)}</div></div>'
        for kind, fields in kinds.items()
    )
    return (
        '<details data-key="add-check"><summary>Add Check</summary><form data-do="check" novalidate>'
        f'<label class="kind">Kind of Check<select data-kind-pick><option value="">Pick one...</option>{options}'
        f"</select></label>{sets}{VERDICT}<p><button>Add Check</button></p>{STATUS}</form></details>"
    )


def _environment(number: int, one: dict) -> str:
    name, defaults = str(one.get("name", "Environment")), one.get("defaults", {})
    shared = "".join(_input(field, defaults.get(field.name)) for field in environment_edit.shared_fields())
    checks = "".join(_check(at, check, defaults) for at, check in enumerate(one.get("checks", [])))
    return (
        f'<div class="env" data-env="{number}" data-was="{escape(name)}"><form data-do="rename" novalidate'
        ' class="named"><label>Environment<input type="text" spellcheck="false" data-field="name"'
        f' value="{escape(name)}"></label><button>Rename</button> <button type="button" data-drop="remove">Remove'
        f' Environment</button>{STATUS}</form><form data-do="shared" novalidate><p class="note">Shared by its'
        f' checks.</p><div class="fields">{shared}</div>{VERDICT}<p><button>Save Shared'
        f" Values</button></p>{STATUS}</form>{checks}{_add_check(defaults)}</div>"
    )


def view(source: Source, now: float) -> str:
    cfg = tomllib.loads(Path(source.config).read_text(encoding="utf-8"))
    try:
        listed = environments.settings(cfg)["list"]
    except ValueError as e:
        return f'<p class="broken"><i class="mark" data-state="bad">&times;</i> {escape(str(e))}</p>'
    said = (
        "Monitoring shows these. How often they are checked, and how long results are kept, are under Environments "
        "above. A command check runs a program, so it can only be written into factory.toml."
    )
    empty = "" if listed else '<p class="note">None is set up yet, so Monitoring shows sample data.</p>'
    return (
        f'<p class="note">{said}</p>{empty}{"".join(_environment(at, one) for at, one in enumerate(listed))}'
        '<form data-do="add" data-key="add" novalidate class="named"><label>New Environment<span class="field">'
        '<input type="text" spellcheck="false" autocomplete="off" data-field="name" data-hot="A" '
        'aria-keyshortcuts="A"><kbd>A</kbd></span></label><button>Add Environment</button>'
        f"{STATUS}</form>"
    )


EXTRA = Extra(
    area=OTHER_PAGES,
    views={"watching": view},
    keys={"settings": {"A": "Name a new environment to watch. Enter adds it"}},
    style="""
.tab#settings .found .watched { display: none; }
.tab#settings:has(tr[hidden]) .watching { display: none; }
.watching .env { margin: 0 0 14px; padding: 4px 14px; border: 1px solid var(--line); border-radius: 6px; }
.watching form { margin: 8px 0; }
.watching p { margin: 6px 0; }
.watching p[role=status]:empty, .watching .verdict:has(.why:empty):has(.sign:empty) { display: none; }
.watching .named { display: flex; flex-wrap: wrap; align-items: end; gap: 8px; }
.watching .named p { flex-basis: 100%; }
.watching .fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr));
  gap: 8px; }
.watching label { display: flex; flex-direction: column; gap: 3px; color: var(--dim); font-size: 13px; }
.watching .named label { flex: 0 1 320px; }
.watching label.kind { max-width: 340px; }
.watching input, .watching select { box-sizing: border-box; width: 100%; font: inherit; color: var(--ink); }
.watching input { padding: 5px 8px; }
.watching .sign { font-style: normal; font-weight: 700; }
.watching .sign[data-state=good] { color: var(--green); }
.watching .sign[data-state=unsure] { color: var(--orange); }
.watching .sign[data-state=bad] { color: var(--failed); }
.watching details { margin: 6px 0; border-top: 1px solid var(--line); padding-top: 6px; }
.watching summary { cursor: pointer; overflow-wrap: anywhere; }
.watching .why { overflow-wrap: anywhere; }
""",
    script="""
{
  const page = document.querySelector("#settings");
  const box = make("div", {className: "watching"});
  const PAUSE_MS = 500, SIGNS = {good: "\\u2713", unsure: "!", bad: "\\u00d7"};
  const SAYS = {good: "This works", unsure: "Not sure", bad: "This is wrong"};
  const pauses = new WeakMap(), asked = new WeakMap();
  let drawn = null;
  box.append(make("h3", {textContent: "Environments to Watch"}), make("div"));
  page.querySelector(".found").after(box);
  const inside = box.lastChild;

  const place = (node) => node.closest("[data-env]")?.dataset.env ?? "";
  const key = (node) => `${place(node)}/${node.closest("[data-key]")?.dataset.key
    ?? node.closest("form")?.dataset.do}`;
  const inputs = (form) => [...form.querySelectorAll("[data-field]")].filter((one) => !one.closest("[hidden]"));
  const picked = (form) => form.querySelector("[data-kind-pick]");
  function showKind(form) {
    for (const part of form.querySelectorAll("[data-of]")) part.hidden = part.dataset.of !== picked(form).value;
  }
  const fields = () => [...inside.querySelectorAll("[data-field], [data-kind-pick]")];
  const spot = (field) => `${key(field)}/${field.closest("[data-of]")?.dataset.of ?? ""}/${field.dataset.field ?? ""}`;
  const changed = (field) => field.tagName === "SELECT" ? field.value !== "" : field.value !== field.defaultValue;

  async function load(forget = () => false) {
    const text = await look("watching");
    if (text === null || text === drawn) return;
    const kept = new Map(fields().filter((one) => changed(one) && !forget(one)).map((one) => [spot(one), one.value]));
    const open = new Set([...inside.querySelectorAll("details[open]")].map(key));
    const at = inside.contains(document.activeElement) ? spot(document.activeElement) : null;
    inside.innerHTML = drawn = text;
    for (const one of inside.querySelectorAll("details")) one.open = open.has(key(one));
    for (const one of fields()) {
      if (!kept.has(spot(one))) continue;
      one.value = kept.get(spot(one));
      if (one.tagName === "SELECT") showKind(one.form);
    }
    if (at) fields().find((one) => spot(one) === at)?.focus();
  }

  function request(form) {
    const {do: what, check} = form.dataset, env = form.closest("[data-env]");
    const wanted = {do: what, env: env ? Number(env.dataset.env) : undefined, was: env?.dataset.was};
    if (what === "add" || what === "rename") return {...wanted, name: inputs(form)[0].value};
    const fresh = what === "check" && check === undefined;
    const values = Object.fromEntries(inputs(form)
      .filter((one) => fresh ? one.value.trim() : one.value !== one.defaultValue)
      .map((one) => [one.dataset.field, one.value]));
    if (what === "shared") return {...wanted, values};
    return {...wanted, check: fresh ? null : Number(check),
      kind: fresh ? picked(form).value : form.dataset.kind, values};
  }

  function mark(form, state = "", why = "") {
    const sign = form.querySelector(".sign");
    if (!sign) return;
    sign.textContent = SIGNS[state] ?? "";
    sign.title = SAYS[state] ?? "";
    sign.dataset.state = state;
    form.querySelector(".why").textContent = why;
  }

  function verify(form) {
    clearTimeout(pauses.get(form));
    const turn = (asked.get(form) ?? 0) + 1;
    asked.set(form, turn);
    mark(form);
    const fresh = picked(form);
    if (fresh && (!fresh.value || inputs(form).some((one) => "needed" in one.dataset && !one.value.trim()))) return;
    pauses.set(form, setTimeout(async () => {
      mark(form, "", "Checking...");
      let found;
      try {
        const line = `environments-check ${JSON.stringify(request(form))}`;
        const reply = await fetch("", {method: "POST", body: new URLSearchParams({line})});
        found = reply.ok ? JSON.parse(await reply.text()) : null;
      } catch {
        found = null;
      }
      found ??= {state: "unsure", why: "Can't check now: the board didn't answer."};
      if (asked.get(form) === turn) mark(form, found.state, found.why);
    }, PAUSE_MS));
  }

  async function send(form, wanted) {
    await once(form, async () => {
      let said = "";
      const spoken = key(form), renumbered = wanted.do === "remove" || wanted.do === "drop";
      clearTimeout(pauses.get(form));
      asked.set(form, (asked.get(form) ?? 0) + 1);
      const line = `environments-set ${JSON.stringify(wanted)}`;
      if (!await call(form, "", line, (text) => { said = text; })) return;
      await load((field) => renumbered || key(field) === spoken);
      const again = [...inside.querySelectorAll("form")].find((one) => !renumbered && key(one) === spoken);
      say(again ?? inside.querySelector("[data-do=add]"), said, true);
    });
  }

  box.addEventListener("submit", (event) => {
    event.preventDefault();
    event.stopPropagation();
    const form = event.target;
    if (picked(form) && !picked(form).value) return say(form, "Pick the kind of check first.");
    send(form, request(form));
  });
  box.addEventListener("click", (event) => {
    const button = event.target.closest("[data-drop]");
    if (!button || !sure(button, "Remove")) return;
    const form = button.closest("form"), env = button.closest("[data-env]");
    send(form, {do: button.dataset.drop, env: Number(env.dataset.env), was: env.dataset.was,
      check: form.dataset.check === undefined ? undefined : Number(form.dataset.check)});
  });
  box.addEventListener("input", (event) => {
    const form = event.target.closest("form");
    if (!form || !["check", "shared"].includes(form.dataset.do)) return;
    if (event.target === picked(form)) showKind(form);
    verify(form);
  });
  const visible = () => { if (!page.hidden) load(); };
  window.addEventListener("hashchange", visible);
  setInterval(visible, 3000);
  load();
}
""",
)
