"""What Set Up With Agent (factory.setup_chat) does beside Settings: the environments, and importing repos.

Each topic says what the agent may propose, checks the proposals, shows old and new, and saves them the way the
page's own buttons do.
"""

import json
import os
import tomllib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from factory import environment_edit, environments, knobs, monitoring_setup, repo_import, services, setup
from factory.config import applied, with_standards
from factory.setup import Refused

Proposals = dict[str, Any]
"""The proposals by name, each {"value", "source"}."""
Rows = list[dict]
"""The repos that were looked up, as factory.repo_import finds them."""


@dataclass(frozen=True)
class Topic:
    """`about` is the job and its rules, `shape` how a proposal is written, and `now` what is set up already.
    `gather` looks up what it can. `look` looks up one more place the agent asks for."""

    title: str
    about: str
    shape: str
    gather: Callable[[str | Path], tuple[str, Rows]]
    now: Callable[[dict, Rows], str]
    check: Callable[[str | Path, list[dict], Proposals, Rows], tuple[Proposals, list[str]]]
    rows: Callable[[dict, Proposals, Rows], str]
    save: Callable[[str, Proposals, Rows], str]
    look: Callable[[str | Path, str], Rows] | None = None
    reads: bool = False
    """Whether its agent may read files. It never changes one."""


def _used(config: str | Path) -> dict:
    return applied(tomllib.loads(Path(config).read_text(encoding="utf-8")))


def _side_by_side(key: str, title: str, old: str, new: str, extra: str) -> str:
    return (
        f'<div class="proposal" data-setting="{escape(key)}"><h4>{escape(title)}</h4><dl>'
        f"<div><dt>Now</dt><dd>{escape(old)}</dd></div><div><dt>New</dt><dd>{escape(new)}</dd></div></dl>{extra}</div>"
    )


def _source(one: dict) -> str:
    return f'<p class="note">From: {escape(one["source"] or "the agent did not say")}</p>'


def _said(one: dict) -> str:
    return " ".join(str(one.get("source", "")).split())[:200]


USES = {repo_import.USE: "Used", repo_import.BRANCH: "Branch Only", repo_import.SKIP: "Not used"}


def _with_tokens(cfg: dict, ask: Callable[[], Rows]) -> Rows:
    environment = dict(os.environ)
    try:
        services.adopt_tokens(cfg, setup.env_file())
        return ask()
    finally:
        os.environ.clear()
        os.environ.update(environment)


def look_up(config: str | Path, where: str) -> Rows:
    """The repos of a group, or of a repo with submodules. Raises SystemExit with why it can't."""
    cfg = with_standards(_used(config))
    return _with_tokens(cfg, lambda: repo_import.found(cfg, where))


def _known(cfg: dict) -> Rows:
    return [
        {"name": name, "path": path, "known": True, "use": repo_import._is(cfg, name)}
        for name, path in services.projects(cfg).items()
    ]


def _repos_gather(config: str | Path) -> tuple[str, Rows]:
    cfg = with_standards(_used(config))
    rows = {row["path"]: row for row in _known(cfg)}
    groups = list(dict.fromkeys(path.rpartition("/")[0] for path in rows if "/" in path))[:3]
    said = []
    for group in groups:
        with suppress(Exception, SystemExit):
            for row in look_up(config, group):
                rows.setdefault(row["path"], row)
            said.append(f"Looked in {group}.")
    return "\n".join(said) or "No group was looked in.", list(rows.values())


def _repos_now(raw: dict, rows: Rows) -> str:
    cfg = with_standards(raw)
    used = {row["path"]: repo_import._is(cfg, row["name"]) for row in _known(cfg)}
    lines = [f"- {row['path']} ({row['name']}): {USES[used.get(row['path'], repo_import.SKIP)]}" for row in rows]
    fixed = knobs.locked_settings(raw) & {"scope.repos", "code.branch_only"}
    locked = f"\nLOCKED, so don't propose a change to it: {', '.join(sorted(fixed))}." if fixed else ""
    return ("\n".join(lines) or "No repo is known yet.") + locked


def _repos_check(
    config: str | Path, proposed: list[dict], before: Proposals, rows: Rows
) -> tuple[Proposals, list[str]]:
    raw = _used(config)
    cfg = with_standards(raw)
    fixed = knobs.locked_settings(raw)
    known = {row["path"]: repo_import._is(cfg, row["name"]) for row in _known(cfg)}
    by = {row["name"]: row for row in rows} | {row["path"]: row for row in rows}
    wanted, refused = dict(before), []
    for one in proposed:
        name, use = str(one.get("name", "")), one.get("value")
        row = by.get(name)
        if row is None:
            refused.append(f"{name[:80]} isn't a repo that was found. Give its group, so it can be looked up.")
            continue
        old = known.get(row["path"], repo_import.SKIP)
        if use not in USES:
            refused.append(f"{row['name']} can be use, branch or skip.")
        elif "scope.repos" in fixed and (use == repo_import.SKIP) != (old == repo_import.SKIP):
            refused.append(f"Repos is locked, so {row['name']} stays as it is.")
        elif "code.branch_only" in fixed and (use == repo_import.BRANCH) != (old == repo_import.BRANCH):
            refused.append(f"Branch Only is locked, so {row['name']} stays as it is.")
        elif use == old:
            wanted.pop(row["path"], None)
        else:
            wanted[row["path"]] = {"value": use, "source": _said(one)}
    return wanted, refused


def _repos_rows(raw: dict, proposals: Proposals, rows: Rows) -> str:
    cfg = with_standards(raw)
    used = {row["path"]: repo_import._is(cfg, row["name"]) for row in _known(cfg)}
    return "".join(
        _side_by_side(path, path, USES[used.get(path, repo_import.SKIP)], USES[one["value"]], _source(one))
        for path, one in proposals.items()
    )


def _repos_save(config: str, proposals: Proposals, rows: Rows) -> str:
    names = {row["path"]: row["name"] for row in rows}
    try:
        return repo_import.add(
            config, [{"name": names[path], "path": path, "use": one["value"]} for path, one in proposals.items()]
        )
    except (Refused, KeyError) as e:
        raise SystemExit(f"Nothing was saved: {e}") from e


def _listed(raw: dict) -> list[dict]:
    return environments.settings(raw)["list"]


def _described(one: dict) -> str:
    """An environment, or a proposal for one, on one line."""
    parts = [f"{name}={value}" for name, value in one.get("shared", one.get("defaults", {})).items()]
    for check in one.get("checks", []):
        fields = ", ".join(f"{k}={v}" for k, v in check.items() if k not in ("name", "kind"))
        parts.append(f"check {check.get('name', check.get('kind'))} ({check.get('kind', 'as before')}): {fields}")
    return "; ".join(parts) or "no values or checks"


def _environments_gather(config: str | Path) -> tuple[str, Rows]:
    cfg = with_standards(_used(config))
    repos = cfg.get("scope", {}).get("repos", [])
    return f"The factory's repos: {', '.join(map(str, repos)) or 'none yet'}.", []


def _environments_now(raw: dict, rows: Rows) -> str:
    kinds = "\n".join(
        f"- {kind}: {', '.join(f.name + (' (needed)' if f.needed else '') for f in fields)}"
        for kind, fields in environment_edit.kinds().items()
    )
    shared = ", ".join(f.name for f in environment_edit.shared_fields())
    listed = "\n".join(f"- {one.get('name', 'Environment')}: {_described(one)}" for one in _listed(raw))
    return (
        f"The kinds of check, each with its fields:\n{kinds}\nThe values an environment's checks can share: {shared}."
        f"\n\nSet up now:\n{listed or 'No environment.'}"
    )


def _environments_check(
    config: str | Path, proposed: list[dict], before: Proposals, rows: Rows
) -> tuple[Proposals, list[str]]:
    wanted, refused = dict(before), []
    listed = _listed(_used(config))
    for one in proposed:
        name = str(one.get("name", "")).strip()
        try:
            value = environment_edit.proposal(listed, name, one.get("value"))
        except Refused as e:
            refused.append(f"{name[:80] or 'An environment'}: {e}")
        else:
            wanted[name] = {"value": value, "source": _said(one)}
    return wanted, refused


def _environments_rows(raw: dict, proposals: Proposals, rows: Rows) -> str:
    old = {str(one.get("name", "Environment")): one for one in _listed(raw)}
    return "".join(
        _side_by_side(
            name,
            name,
            _described(old[name]) if name in old else "Not set up",
            _described(one["value"]),
            _source(one),
        )
        for name, one in proposals.items()
    )


def _environments_save(config: str, proposals: Proposals, rows: Rows) -> str:
    return environment_edit.save_all(config, json.dumps({name: one["value"] for name, one in proposals.items()}))


def _monitoring_check(
    config: str | Path, proposed: list[dict], before: Proposals, rows: Rows
) -> tuple[Proposals, list[str]]:
    return monitoring_setup.check(config, proposed, before, _listed(_used(config)))


def _monitoring_rows(raw: dict, proposals: Proposals, rows: Rows) -> str:
    listed = {name: one for name, one in proposals.items() if not name.startswith("plugins/")}
    return _environments_rows(raw, listed, rows) + monitoring_setup.rows(proposals)


def _monitoring_save(config: str, proposals: Proposals, rows: Rows) -> str:
    return monitoring_setup.install(config, proposals)


TOPICS = {
    monitoring_setup.NAME: Topic(
        title="Monitoring",
        about=monitoring_setup.ABOUT,
        shape=monitoring_setup.SHAPE,
        gather=monitoring_setup.gather,
        now=_environments_now,
        check=_monitoring_check,
        rows=_monitoring_rows,
        save=_monitoring_save,
        reads=True,
    ),
    "repos": Topic(
        title="Import Repos",
        about=(
            "You help a person pick the repos their software factory works in. Each is used, branch only (a branch is"
            " pushed there and no MR is opened, such as for a subcontractor's repo) or not used. You can propose only"
            " repos listed below. To have another group, organization, project or repo with submodules looked up,"
            ' add "look": <its path or link> to your answer, and you are asked again with what is there.'
        ),
        shape='{"name": <the repo\'s path>, "value": "use", "branch" or "skip", "source": <why, in a few words>}',
        gather=_repos_gather,
        now=_repos_now,
        check=_repos_check,
        rows=_repos_rows,
        save=_repos_save,
        look=look_up,
    ),
    "environments": Topic(
        title="Environments",
        about=(
            "You help a person set up the environments their software factory watches, and their checks. You can add"
            " an environment, its shared values and its checks, and change them. You can't remove or rename one, and"
            " a check that runs a command is set only in factory.toml. Keys are pasted on the Environment Settings"
            " page, never here."
        ),
        shape=(
            '{"name": <environment>, "value": {"shared": {<field>: <text>}, "checks": [{"name": <check>, "kind":'
            ' <kind>, <field>: <text>}]}, "source": <where it came from, in a few words>}. One proposal holds all'
            " that changes in one environment"
        ),
        gather=_environments_gather,
        now=_environments_now,
        check=_environments_check,
        rows=_environments_rows,
        save=_environments_save,
    ),
}
