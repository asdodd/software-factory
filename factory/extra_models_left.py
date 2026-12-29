"""Models That Left: a header line that says once which model its tool no longer offers."""

import json

from factory import catalog
from factory.board_tab import DASHBOARD, Extra, Source
from factory.config import load_config
from factory.knobs import KNOBS

NAMING = (
    *(f"agent.models.{one}" for one in ("default", "triage", "plan", "work", "review")),
    "agent.choose.lowest_model",
)


def _left(source: Source, now: float) -> str:
    """[[at, model's name, the settings that still name it], ...]."""
    agent = load_config(source.config).get("agent", {})
    named = {name: agent.get(name.split(".")[1], {}).get(name.split(".")[2]) for name in NAMING}
    return json.dumps([
        [
            one["at"],
            one["name"],
            [KNOBS[name].title if name in KNOBS else name for name, model in named.items() if model == one["model"]],
        ]
        for one in catalog.kept(source.state).get("left", [])
    ])


EXTRA = Extra(
    area=DASHBOARD,
    views={"models-left": _left},
    style="""
.gone { display: flex; align-items: center; gap: 12px; margin-top: 10px; padding: 8px 12px; background: var(--card);
  border: 1px solid var(--line); border-left: 4px solid var(--orange); border-radius: 6px; }
.gone[hidden] { display: none; }
.gone div { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.gone p { margin: 0; }
.gone button { white-space: nowrap; }
""",
    script="""
{
  const TOLD = "models-left-told";
  const said = make("div");
  const got = make("button", {type: "button", textContent: "Got It"});
  addHot(got, "U");
  const box = make("div", {className: "gone", hidden: true}, said, got);
  document.querySelector("header").append(box);
  let latest = 0;
  got.addEventListener("click", () => {
    localStorage.setItem(TOLD, latest);
    box.hidden = true;
  });
  tables.push({page: document.querySelector("header"), draw() {}, load: async () => {
    const told = Number(localStorage.getItem(TOLD));
    const news = JSON.parse(await look("models-left") ?? "[]").filter(([at]) => at > told);
    latest = Math.max(0, ...news.map(([at]) => at));
    const lines = news.map(([, name, settings]) => {
      const still = settings.length
        ? ` ${settings.join(" and ")} still ${settings.length === 1 ? "names" : "name"} it. Pick another model there.`
        : " A setting that still names it needs another one.";
      return `${name} is no longer offered, so it is out of Imported Models and Your Ranking.${still}`;
    });
    if (lines.join("\\n") !== [...said.children].map((one) => one.textContent).join("\\n")) {
      said.replaceChildren(...lines.map((textContent) => make("p", {textContent})));
    }
    box.hidden = !lines.length;
  }});
}
""",
    keys={"": {"U": "Closes the note about a model that left"}},
)
