"""Claim Overnight: on Up Next. The factory claims tickets by itself until the time you pick."""

import json
import time

from factory import overnight
from factory.board_tab import UP_NEXT, Extra, Source, Step
from factory.config import load_config


def _overnight(source: Source, now: float) -> str:
    end = overnight.until(source.control)
    return json.dumps({
        "until": time.strftime("%A %H:%M", time.localtime(end)) if now < end else "",
        "always": load_config(source.config)["supervisor"]["claim"] == "auto",
    })


EXTRA = Extra(
    area=UP_NEXT,
    views={"overnight": _overnight},
    style="""
.overnight { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0 0 12px; padding: 8px 12px;
  border: 1px solid var(--line); border-radius: 6px; color: var(--dim); }
.overnight.on { border-color: var(--blue); color: var(--ink); }
.overnight [role=status] { margin: 0; }
""",
    script="""
{
  const said = make("span"), at = make("input", {type: "time", value: "08:00", required: true});
  const go = make("button", {textContent: "Claim Overnight"});
  const status = make("p");
  status.setAttribute("role", "status");
  at.setAttribute("aria-label", "Until");
  addHot(go, "Shift+N");
  const form = make("form", {className: "overnight", hidden: true}, said, at, go, status);
  ready.querySelector(".bar").after(form);
  let on = false;

  async function load() {
    const text = await look("overnight");
    if (text === null) return;
    const {until, always} = JSON.parse(text);
    on = Boolean(until);
    form.hidden = always;
    form.classList.toggle("on", on);
    at.hidden = on;
    set(said, "textContent", on ? `The factory claims the most urgent tickets by itself until ${until}.`
      : "You pick what is claimed, or let the factory claim the most urgent tickets until");
    if (!go.textContent.startsWith(SURE)) set(go, "textContent", on ? "Stop Claiming" : "Claim Overnight");
  }
  tables.push({page: ready, draw() {}, onKey: () => false, load});

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!on && !sure(go, "Start")) return;
    once(form, async () => {
      if (await call(form, "", `overnight ${on ? "off" : at.value}`)) say(form, "");
      await load();
    });
  });
}
""",
    keys={"ready": {"Shift+N": "Starts or stops overnight claiming. Press it twice to start"}},
    deeper=(
        Step(
            "ready",
            "Claim Overnight",
            "Claim Overnight keeps claiming until the time you give.",
            at="#ready .overnight",
            needs="#ready .overnight",
            order=40,
        ),
    ),
)
