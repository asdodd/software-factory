"""The models a Claude API organization can use and their limits, from Anthropic's Rate Limits API.

It needs an Admin API key, and calls no model. It reports each limit but not how much of it is left: only the
answer to a model call says that. A workspace can have lower limits than the ones shown.
https://platform.claude.com/docs/en/manage-claude/rate-limits-api
"""

import re

from factory.remote import Rest
from factory.store import Model, ModelLimit

KEY = "ANTHROPIC_ADMIN_KEY"
VERSION = "2026-10-21"
RATE = re.compile(r"(\w+?)_per_([a-z]+)(_cache_aware)?")
FAST = {"fast_itpmca": "fast mode input tokens", "fast_otpm": "fast mode output tokens"}


def _limit(raw: dict) -> ModelLimit:
    kind, rate = raw["type"], RATE.fullmatch(raw["type"])
    if rate:
        unit, per = rate[1] + (" (cache aware)" if rate[3] else ""), rate[2]
    else:
        unit, per = FAST.get(kind, kind), "minute" if kind in FAST else ""
    return ModelLimit(unit=unit.replace("_", " "), per=per, limit=raw["value"], left=None)


class Anthropic:
    def __init__(self, settings: dict):
        self.api = Rest(
            settings.get("url", "https://api.anthropic.com"),
            settings.get("token_env", KEY),
            "x-api-key",
            "",
            "Anthropic",
            {"anthropic-version": VERSION},
        )

    def models(self) -> list[Model]:
        found: list[Model] = []
        params = {"group_type": "model_group"}
        while True:
            answer = self.api.call("GET", "/v1/organizations/rate_limits", None, **params)
            for group in answer["data"]:
                limits = [_limit(raw) for raw in group["limits"]]
                found += [
                    Model(
                        model=model,
                        name=model,
                        chosen=False,
                        limits=limits,
                        shares=[other for other in group["models"] if other != model],
                    )
                    for model in group["models"]
                ]
            if not answer.get("next_page"):
                return found
            params["page"] = answer["next_page"]
