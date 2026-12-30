"""The one process that holds pasted keys: the served board, which takes the paste.

It runs the checks and log queries that need them, with its own settings, and answers with what they found. A request
names an environment, and nothing that would choose a program.
"""

import resource
from pathlib import Path

from factory import env_keys, env_logs, environments, keeper
from factory.config import load_config


def answer(config: str, request: dict) -> dict:
    if request.get("do") == "look":
        return {"found": environments.ran_for(config, str(request.get("environment")))}
    if request.get("do") == "logs":
        names = ("environment", "query", "group", "stream", "text", "at")
        environment, query, group, stream, text, at = (str(request.get(name, "")) for name in names)
        try:
            hours = float(request.get("hours", env_logs.HOURS))
            said = env_logs.answer(load_config(config), environment, query, group, stream, text, at, hours, False)
            return {"said": said}
        except SystemExit as e:
            return {"error": str(e)}
    return {"error": "that isn't something the keys are for"}


def start(config: str, control: str | Path) -> keeper.Server | None:
    """Take up holding keys. No core file of this process, or of a command it runs, is written."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))
    env_keys.drop_old(control)
    env_keys.tell_old(control)
    path = str(Path(config).resolve())
    return keeper.serve(control, lambda request: answer(path, request))
