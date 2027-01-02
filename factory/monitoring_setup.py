"""Set Up Monitoring With Agent: an agent reads the code that is worked on, and proposes the checks of its
environments and the plug-ins in plugins/ that shape the Monitoring pages to it.

The agent can only read. Its code runs in the factory with the person's tokens, so it is shown in full and written
only when the person presses Install. factory.setup_chat holds the conversation.
"""

import json
import re
from html import escape
from pathlib import Path

from factory import environment_edit, plugins, services
from factory.board_tab import MONITORING, Tab
from factory.config import load_config, with_standards
from factory.probing import probes
from factory.setup import Refused
from factory.store import monitoring_set_up_path, write_atomic

NAME = "monitoring"
MARK = "# Written by Set Up Monitoring With Agent. Refresh Setup may rewrite it.\n"
FILE = re.compile(r"plugins/(probe|tab)_[a-z0-9_]{1,40}\.py")
MOST_FILES, MOST_CHARS = 6, 100_000
BUTTON = f'data-ask-agent="{NAME}"'

ABOUT = (
    "You shape the Monitoring pages of a person's software factory to their code. Read the repos listed below to find"
    " what runs, where it is deployed and how its health shows: deploy and infrastructure files, health addresses,"
    " alarms, scheduled jobs, queues and logs. Then propose the environments and checks, and, only where the kit has"
    " nothing that does it, plug-ins in plugins/. The kit's own files in factory/ never change. Keys are pasted on the"
    " Environment Settings page, never here.\n\nThe plug-ins, each one file with everything it needs:\n-"
    " plugins/probe_<name>.py has PROBES, {kind: function}: a new kind of check. Read factory/api.py,"
    " factory/probing.py and factory/probe_any.py first. It only reads. Give each function @declare(...) for its"
    " settings and a docstring that says what it checks. The number it returns in `metrics` is charted on Environment"
    " Health.\n- plugins/tab_<name>.py has TAB, a page of the Monitoring group. Read factory/api.py,"
    " factory/board_tab.py, the kit's factory/tab_environments.py and the page's script in factory/board_page.py"
    " first. To change a page of the kit a little, give your TAB its name, made with dataclasses.replace(<the kit's"
    ' TAB>, view=...). `api.kit_tab("environments")` is the kit\'s. To rewrite it completely, make a new Tab with its'
    " name and your own view, body, bar, style, script, dialogs, keys and views. The body's element with class `found`"
    " is filled with what view returns; views are fetched by the script with look(<name>). Escape what is shown. The"
    " script runs by itself in the person's browser, loads nothing from outside, and does only what the page is for. A"
    f" rewrite of Environment Health keeps a button with {BUTTON}.\nUse only the standard library and factory.api:"
    " import nothing else from factory/. Write no token, password or key in a file. Name no person."
)
SHAPE = (
    '{"name": <environment>, "value": {"shared": {<field>: <text>}, "checks": [{"name": <check>, "kind": <kind>,'
    ' <field>: <text>}]}, "source": <where it came from>} for an environment, or {"name": "plugins/<file>.py",'
    ' "value": <the whole file, or null to delete one that was written here before>, "source": <what it is for>} for'
    " a plug-in"
)


def written() -> dict[str, str]:
    """The plug-ins that were written here, by name."""
    found = {}
    for path in sorted(plugins.FOLDER.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if text.startswith(MARK):
            found[f"{plugins.FOLDER.name}/{path.name}"] = text
    return found


def done(state: str | Path) -> bool:
    """Whether it was set up once, here or in the copy this one came from."""
    return monitoring_set_up_path(state).exists() or bool(written())


def gather(config: str | Path) -> tuple[str, list[dict]]:
    cfg = with_standards(load_config(config))
    repos = "\n".join(f"- {name}: repos/{name}" for name in services.projects(cfg))
    mine = [path for path in sorted(plugins.FOLDER.glob("*.py")) if path.name != "__init__.py"]
    ours = written()
    by_hand = [path.name for path in mine if f"{plugins.FOLDER.name}/{path.name}" not in ours]
    said = "".join(f"\n{name}:\n{text}" for name, text in ours.items())
    return (
        (
            f"The repos, to read:\n{repos or 'None yet.'}\nPlug-ins written by hand, which you can't change:"
            f" {', '.join(by_hand) or 'none'}.\nPlug-ins written here before:{said or ' none'}"
        ),
        [],
    )


def _file(name: str, value: object) -> str | None:
    """The file as it would be written, or None to delete it. Raises Refused."""
    if not FILE.fullmatch(name):
        raise Refused("a plug-in is plugins/probe_<name>.py or plugins/tab_<name>.py")
    path = plugins.FOLDER / name.partition("/")[2]
    if path.exists() and not path.read_text(encoding="utf-8").startswith(MARK):
        raise Refused("it was written by hand, so only you change it")
    if value is None:
        if not path.exists():
            raise Refused("there is no such file")
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > MOST_CHARS:
        raise Refused(f"it should be the file's text, of at most {MOST_CHARS:,} characters")
    text = MARK + value.removeprefix(MARK).rstrip() + "\n"
    try:
        compile(text, name, "exec")
    except (SyntaxError, ValueError) as e:
        raise Refused(f"it isn't Python: {e}") from None
    return text


def _new_kinds(value: object, files: dict) -> bool:
    """Whether checks ask for a kind that only a proposed plug-in has, so they can't be checked before it is there."""
    checks = value.get("checks") if isinstance(value, dict) else None
    if not isinstance(checks, list):
        return False
    known = probes()
    asked = {str(one.get("kind")) for one in checks if isinstance(one, dict) and one.get("kind")}
    code = "".join(one["value"] or "" for name, one in files.items() if name.startswith("plugins/probe_"))
    new = asked - set(known)
    return bool(new) and all(f'"{kind}"' in code or f"'{kind}'" in code for kind in new)


def check(config: str | Path, proposed: list[dict], before: dict, listed: list[dict]) -> tuple[dict, list[str]]:
    """Plug-ins first, since an environment's checks may need their kinds."""
    wanted, refused = dict(before), []
    for one in sorted(proposed, key=lambda one: not str(one.get("name", "")).startswith("plugins/")):
        name, value = str(one.get("name", "")).strip(), one.get("value")
        source = " ".join(str(one.get("source", "")).split())[:200]
        files = {key: found for key, found in wanted.items() if key.startswith("plugins/")}
        try:
            if name.startswith("plugins/"):
                value = _file(name, value)
                if name not in files and len(files) >= MOST_FILES:
                    raise Refused(f"there can be at most {MOST_FILES} plug-ins at once")
            elif not _new_kinds(value, files):
                value = environment_edit.proposal(listed, name, value)
        except Refused as e:
            refused.append(f"{name[:80] or 'An environment'}: {e}")
        else:
            wanted[name] = {"value": value, "source": source}
    return wanted, refused


def rows(proposals: dict) -> str:
    """The proposed plug-ins, each with all its code."""
    found = ""
    for name, one in proposals.items():
        if not name.startswith("plugins/"):
            continue
        code = one["value"]
        what = (
            "<p>Deletes this file.</p>"
            if code is None
            else (
                f"<details><summary>Read the Code, {len(code.splitlines())} lines</summary><pre>{escape(code)}</pre>"
                "</details>"
            )
        )
        found += (
            f'<div class="proposal" data-setting="{escape(name)}"><h4>{escape(name)}</h4>'
            f'<p class="note">For: {escape(one["source"] or "the agent did not say")}</p>{what}</div>'
        )
    if not found:
        return ""
    return (
        '<p class="problem">This code runs in the factory with your tokens and pasted keys, and a page\'s script in'
        f" your browser. Read it before you install it.</p>{found}"
    )


def _unfit(names: list[str]) -> str:
    """Why a plug-in that was just written can't be used, or ""."""
    from factory import board_tabs

    for name in names:
        stem = Path(name).stem
        kind = stem.partition("_")[0]
        loaded = {module.__name__.rpartition(".")[2]: module for module in plugins.modules(kind)}
        if stem not in loaded:
            return f"{name}: {plugins.BROKEN.get(f'{stem}.py', 'it did not load')}"
        if kind != "tab":
            continue
        tab: Tab = loaded[stem].TAB
        kits = {one.name: one for one in board_tabs.kit_tabs()}.get(tab.name)
        if tab.group != MONITORING or (kits and kits.group != MONITORING):
            return f"{name}: it can only be a page of the {MONITORING} group"
        if kits and BUTTON in kits.body and BUTTON not in tab.body:
            return f"{name}: it leaves out the page's set-up button"
    return ""


def install(config: str, proposals: dict) -> str:
    """Write the plug-ins and then the environments, or nothing."""
    files = {name: one["value"] for name, one in proposals.items() if name.startswith("plugins/")}
    listed = {name: one["value"] for name, one in proposals.items() if name not in files}
    before: dict[str, str | None] = {}
    try:
        for name, text in files.items():
            _file(name, text)
            path = plugins.FOLDER / name.partition("/")[2]
            before[name] = path.read_text(encoding="utf-8") if path.exists() else None
            _put(path, text)
        if why := _unfit([name for name, text in files.items() if text is not None]):
            raise Refused(why)
        said = environment_edit.save_all(config, json.dumps(listed)) if listed else ""
    except (Refused, SystemExit, OSError) as e:
        for name, text in before.items():
            _put(plugins.FOLDER / name.partition("/")[2], text)
        raise SystemExit(f"Nothing was saved: {str(e).removeprefix('Nothing was saved: ')}") from e
    write_atomic(monitoring_set_up_path(load_config(config)["supervisor"]["state_dir"]), "")
    return f"Saved {len(files)} plug-ins. {said}".strip()


def _put(path: Path, text: str | None) -> None:
    if text is None:
        path.unlink(missing_ok=True)
    else:
        write_atomic(path, text)
