"""How many requests each model has left, as the provider itself reports it.

[limits] command in factory.toml asks the provider without calling a model, and
prints a JSON list: [{"model": "claude-opus-5-5", "left": 212, "limit": 300}].
It should read its token from the environment, because errors show the command.
[limits.models] picks the models to show: each one's exact ID, as API calls and
[agent.models] use it, and the name the board gives it.
"""

import json
import subprocess

from factory.store import ModelLimit

TIMEOUT_SECONDS = 30


def ask(command: list[str], models: dict[str, str]) -> list[ModelLimit]:
    """The chosen models' limits, in that order, or all of them when none are chosen."""
    run = subprocess.run(command, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=True,
                         stdin=subprocess.DEVNULL)
    given = {entry["model"]: entry for entry in json.loads(run.stdout)}
    found = []
    for model in models or given:
        if model not in given:
            raise ValueError(f"the provider reported nothing for {model}")
        limit, left = float(given[model]["limit"]), float(given[model]["left"])
        if not limit > 0:
            raise ValueError(f"the limit for {model} is {limit}")
        found.append(ModelLimit(model=model, name=models.get(model, model), left=round(min(max(left, 0), limit)),
                                limit=round(limit)))
    return found
