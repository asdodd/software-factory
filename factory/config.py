"""Read factory.toml."""

import tomllib
from pathlib import Path

DEFAULTS = {"max_agents": 1, "max_tickets": 5, "lease_minutes": 15, "max_restarts": 3, "max_failures": 5,
            "poll_minutes": 10, "conflict_minutes": 60,
            "state_dir": "state/supervisor"}


def load_config(path: str | Path) -> dict:
    cfg = tomllib.loads(Path(path).read_text())
    sup = {**DEFAULTS, **cfg.get("supervisor", {})}
    sup["state_dir"] = str(Path(sup["state_dir"]).expanduser())
    sup["control_dir"] = str(Path(sup.get("control_dir", sup["state_dir"])).expanduser())
    cfg["supervisor"] = sup
    return cfg
