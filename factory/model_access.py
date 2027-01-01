"""How the factory reaches models: the harness it calls, and the models and limits that harness's provider reports.

Claude Code and Codex are built in. Another way in is a plug-in, `plugins/model_<name>.py`, with
`MODELS = {"<program>": Access(...)}`, named by the program its commands run. `[agent] harness = "<program>"` in
factory.toml uses it.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from factory import plugins

COMMANDS = ("first", "resume", "attach", "suggest", "ops", "ops_resume")
"""The settings of [agent] that run the harness."""


@dataclass(frozen=True)
class Access:
    """One harness. Everything but `effort_args` and `sign_in` may be left out for one that is built in.

    `commands` gives the [agent] settings that a harness of its own needs: COMMANDS, and `model_args`. They take the
    placeholders of Claude Code's. `suggest` and `ops` runs must not be able to change anything.
    `models(start, env)` returns [{"model", "name", "source", "efforts"}], `start` being the command up to the program.
    `limits(settings)` is given [limits] and returns what factory.limits reports, one entry per model.
    `read(returncode, stdout, stderr)` turns what a run printed into {"result", "is_error", "num_turns",
    "total_cost_usd"}. Say "rate limit" or "Not logged in" in the result when a run ends for that.
    """

    effort_args: Sequence[str] = ()
    sign_in: str = ""
    source: str = ""
    commands: Mapping[str, Sequence[str]] = field(default_factory=dict)
    models: Callable[[list[str], Mapping[str, str] | None], list] | None = None
    limits: Callable[[dict], list] | None = None
    read: Callable[[int, str, str], dict] | None = None


OWN = {
    "claude": Access(effort_args=("--effort", "{effort}"), sign_in="run claude in a terminal and type /login"),
    "codex": Access(effort_args=("-c", 'model_reasoning_effort="{effort}"'), sign_in="run codex login in a terminal"),
}


def accesses() -> dict[str, Access]:
    """Asked each time, not at import, so that a plug-in may import any part of the factory."""
    return plugins.merged("model", OWN)


def applied(cfg: dict) -> dict:
    """The settings with [agent] harness filled in. What factory.toml gives itself stays.

    A command that the harness lacks, or a harness that no file has, runs nothing: work never goes to another
    provider by mistake.
    """
    agent = cfg.get("agent", {})
    name = agent.get("harness") if isinstance(agent, dict) else None
    if not name:
        return cfg
    access = accesses().get(name)
    commands = dict(access.commands) if access else {}
    if name not in OWN:
        missing = [f"no-{name}-command-in-plugins"]
        commands = {**{one: missing for one in COMMANDS}, "model_args": [], **commands}
    cfg = {**cfg, "agent": {**{key: list(value) for key, value in commands.items()}, **agent}}
    limits = cfg.get("limits", {})
    if access and access.limits and not {"kind", "command"} & set(limits):
        cfg["limits"] = {**limits, "kind": name}
    return cfg
