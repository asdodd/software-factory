"""The Environment Settings page: environments, their checks, how often they are looked at, and pasted keys."""

import time
import tomllib
from html import escape
from pathlib import Path
from typing import Any

from factory import env_keys, environment_edit, environments, knobs
from factory.board_tab import MONITORING, Source, Step, Tab, Task
from factory.config import with_standards
from factory.probing import NAMES, PAIRS, Field, probes
from factory.setup import Refused

VERDICTS = {
    env_keys.ACCEPTED: ("ok", "\u25cf The environment accepts them."),
    env_keys.REFUSED: ("bad", "\u25a0 They ran out or were refused. Paste new ones."),
    env_keys.UNCHECKED: ("unknown", "? No check has used them yet."),
}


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


def _held(held: env_keys.Held | None, now: float, why: str = "") -> str:
    if not held:
        return '<p class="note">No keys are set. Its checks use the factory\'s own sign-in.</p>'
    state, said = VERDICTS[env_keys.verdict(held, now)]
    if not env_keys.holds(held):
        state, said = "bad", f"\u25a0 {env_keys.LOST}"
    elif why:
        state, said = "bad", f"\u25a0 {why}"
    names = ", ".join(f"<code>{escape(name)}</code>" for name in held["names"])
    since = time.strftime("%b %-d at %H:%M", time.localtime(held["since"]))
    return (
        f'<p>Set since {since}: {names}</p><p class="verdict-of" data-status="{state}">{said}</p>'
        '<p><button type="button" data-forget>Forget</button></p>'
    )


def _keys(name: str, held: env_keys.Held | None, now: float, why: str = "") -> str:
    return (
        '<form data-do="keys" data-key="keys" novalidate class="keys"'
        f' data-keys-of="{escape(name)}"><h4>Keys</h4>{_held(held, now, why)}<label>Paste Keys<textarea rows="3"'
        ' spellcheck="false" autocomplete="off" autocapitalize="off" data-field="keys" placeholder="export'
        ' AWS_ACCESS_KEY_ID=..."></textarea></label><p class="note">Lines of export NAME=value or NAME=value, or an'
        " AWS credentials section. <b>They are never passed to an agent.</b> The factory itself gives them to the"
        " check or log query that needs them, only for this environment. They are forgotten when the factory restarts,"
        f" and are never shown again.</p><p><button>Save Keys</button></p>{STATUS}</form>"
    )


def _environment(number: int, one: dict, keys: str) -> str:
    name, defaults = str(one.get("name", "Environment")), one.get("defaults", {})
    shared = "".join(_input(field, defaults.get(field.name)) for field in environment_edit.shared_fields())
    checks = "".join(_check(at, check, defaults) for at, check in enumerate(one.get("checks", [])))
    return (
        f'<div class="env" data-env="{number}" data-was="{escape(name)}"><form data-do="rename" novalidate'
        ' class="named"><label>Environment<input type="text" spellcheck="false" data-field="name"'
        f' value="{escape(name)}"></label><button>Rename</button> <button type="button" data-drop="remove">Remove'
        f' Environment</button>{STATUS}</form><form data-do="shared" novalidate><p class="note">Its checks share'
        f' these values.</p><div class="fields">{shared}</div>{VERDICT}<p><button>Save Shared'
        f" Values</button></p>{STATUS}</form>{keys}{checks}{_add_check(defaults)}</div>"
    )


def _often(cfg: dict) -> str:
    """The settings of every environment, as [environments] has them."""
    try:
        fixed = knobs.locked_settings(cfg)
    except Refused:
        fixed = set(knobs.KNOBS)
    boxes = ""
    for name in ("environments.every_minutes", "environments.keep_days"):
        knob = knobs.KNOBS[name]
        value, _ = knobs.now(cfg, knob, {})
        off = " disabled" if name in fixed else ""
        meaning = f"{knob.meaning} It is locked." if off else knob.meaning
        boxes += (
            f'<form data-do="knob" data-key="{name}" novalidate class="named"><label>{escape(knob.title)}, {knob.unit}'
            f'<input type="number" min="{knob.low:g}" step="any" data-field="{name}" value="{escape(str(value))}"{off}>'
            f'</label><button{off}>Save</button><p class="note">{escape(meaning)}</p>{STATUS}</form>'
        )
    return boxes


def _how_to() -> str:
    kinds = "".join(
        f"<dt><code>{escape(kind)}</code></dt><dd>{escape((probe.__doc__ or '').strip())}</dd>"
        for kind, probe in sorted(probes().items())
    )
    return (
        '<p class="note">No environment is set up yet. Environment Health shows sample data. Add one below, or in'
        f" factory.toml, like this:</p><details><summary>An Example</summary><pre>{escape(environments.SAMPLE)}</pre>"
        f"</details><details><summary>The Kinds of Check</summary><dl>{kinds}</dl></details>"
    )


def view(source: Source, now: float) -> str:
    cfg = with_standards(tomllib.loads(Path(source.config).read_text(encoding="utf-8")))
    try:
        listed = environments.settings(cfg)["list"]
    except ValueError as e:
        return f'<p class="problem">{escape(str(e))}</p>'
    held = env_keys.load(source.control)
    checks = environments.checks(cfg)
    shown = ""
    for at, one in enumerate(listed):
        name = str(one.get("name", "Environment"))
        mine = [check for check in checks if check.environment == name]
        why = ""
        for check in mine:
            said = env_keys.given(source.control, name, check.kind, check.settings)[1]
            if said == env_keys.STDIN_ONLY:
                why = why or f"{escape(check.name)}: {escape(said)}"
            elif said == env_keys.CHANGED:
                why = why or said
        shown += _environment(at, one, _keys(name, held.get(name), now, why))
    old = (
        '<form data-do="old" data-key="old" novalidate><p class="problem">A keys.json that an earlier version left '
        f"was deleted. Keys are now kept in memory only.</p><p><button>Got It</button></p>{STATUS}</form>"
        if env_keys.old_deleted(source.control)
        else ""
    )
    return (
        f"{old}{_often(cfg) if listed else _how_to()}{shown}"
        '<form data-do="add" data-key="add" novalidate class="named"><label>New Environment'
        '<input type="text" spellcheck="false" autocomplete="off" data-field="name" data-hot="A" '
        'aria-keyshortcuts="A"></label><button data-label="A">Add Environment</button>'
        f"{STATUS}</form>"
        '<p class="note">Command checks run programs. Add them in factory.toml.</p>'
    )


TAB = Tab(
    group=MONITORING,
    place=7,
    name="environment-settings",
    title="Environment Settings",
    icon='<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    view=lambda source, now: "",
    views={"watching": view},
    body=(
        '<div class="found" hidden></div><p><button type="button" data-ask-agent="environments" data-hot="K">Set Up'
        ' With Agent</button></p><div class="watching"><div></div></div>'
    ),
    keys={
        "environment-settings": {
            "A": "Names a new environment. Enter adds it",
            "K": "Sets up with an agent: it asks, and you save what it proposes",
        }
    },
    style="""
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
.watching h4 { margin: 0; font-size: 14px; }
.watching .keys { border-top: 1px solid var(--line); padding-top: 8px; }
.watching .keys p { overflow-wrap: anywhere; }
.watching textarea { box-sizing: border-box; width: 100%; padding: 5px 8px; font: 13px ui-monospace, monospace;
  color: var(--ink); resize: vertical; }
.watching [data-status=ok] { color: var(--green); }
.watching [data-status=bad] { color: var(--failed); }
.watching [data-status=unknown] { color: var(--dim); }
.watching pre { overflow-x: auto; padding: 10px; background: var(--card); border-radius: 6px; }
.watching dd { margin: 0 0 4px 18px; overflow-wrap: anywhere; }
""",
    script="""
{
  const page = document.querySelector("#environment-settings");
  const box = page.querySelector(".watching");
  const PAUSE_MS = 500, SIGNS = {good: "\\u2713", unsure: "!", bad: "\\u00d7"};
  const SAYS = {good: "This works", unsure: "Not sure", bad: "This is wrong"};
  const pauses = new WeakMap(), asked = new WeakMap();
  let drawn = null;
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
    if (what === "knob") return {do: what, values: {[inputs(form)[0].dataset.field]: inputs(form)[0].value.trim()}};
    if (what === "old") return {do: "seen"};
    if (what === "keys") {
      return {do: "set", env: env.dataset.was, text: inputs(form)[0].value};
    }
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
      const line = wanted.do === "knob" ? `settings ${JSON.stringify(wanted.values)}`
        : ["set", "forget", "seen"].includes(wanted.do) ? `environment-keys ${JSON.stringify(wanted)}`
        : `environments-set ${JSON.stringify(wanted)}`;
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
    const forget = event.target.closest("[data-forget]");
    if (forget && sure(forget, "Forget")) {
      send(forget.closest("form"), {do: "forget", env: forget.closest("[data-env]").dataset.was});
    }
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
  let wanted = null;
  function reveal() {
    const form = wanted && [...inside.querySelectorAll(".keys")].find((one) => one.dataset.keysOf === wanted);
    if (!form || page.hidden) return;
    wanted = null;
    form.querySelector("textarea").focus();
    bringIntoView(form);
  }
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-keys-for]");
    if (link) wanted = link.dataset.keysFor;
  });
  const visible = () => { if (!page.hidden) load().then(reveal); };
  window.addEventListener("hashchange", () => setTimeout(visible));
  setInterval(visible, 3000);
  load();
}
""",
    tour=(
        Step(
            "environment-settings",
            "Environment Settings",
            "Add your environments and their checks here.",
            order=10,
        ),
        Step(
            "environment-settings",
            "Paste Keys",
            "When a check needs keys, paste the export lines into the environment's Paste Keys box. The "
            "factory uses them itself: no agent is given them, and the page never shows them again. They "
            "are kept in memory only, so paste them again after a restart or when the page says they ran "
            "out.",
            at="nav [data-page=environment-settings], #environment-settings [data-env='0'] .keys",
            order=20,
        ),
    ),
    deeper=(
        Step(
            "environment-settings",
            "Checks and Their Limits",
            "Each check has its own fields, such as when a number is a warning or a problem. Save Check keeps them.",
            at="#environment-settings details",
            first=True,
            task=Task(
                "Open a check.",
                "#environment-settings summary",
            ),
        ),
    ),
)
