"""Claim Until Full, on Up Next: claims the tickets at the top of the list until the factory holds its most."""

from factory.board_tab import UP_NEXT, Extra

EXTRA = Extra(
    area=UP_NEXT,
    style="""
#ready .fill { margin-left: auto; white-space: nowrap; }
#ready .fill ~ .new { margin-left: 0 !important; }
""",
    script="""
{
  const fill = make("button", {type: "button", className: "fill", textContent: "Claim Until Full"});
  addHot(fill, "Shift+G");
  ready.querySelector(".bar .when").before(fill);
  ready.querySelector(".bar .when").style.marginLeft = 0;

  function next() {
    const [now, most] = (claimed.textContent.match(/\\d+/g) ?? [0, 0]).map(Number);
    return [...ready.querySelectorAll("[data-claim]")]
      .filter((button) => !button.dataset.waits && button.getClientRects().length)
      .map((button) => button.dataset.claim).slice(0, Math.max(0, most - now));
  }

  fill.addEventListener("click", () => {
    const keys = next();
    if (!keys.length) return say(ready, "There is no room, or nothing here to claim.");
    if (!sure(fill, `Claim ${keys.length}`)) return;
    once(ready, async () => {
      let done = 0;
      for (const key of keys) {
        let said = "";
        if (!await call(ready, "", `claim ${key}`, (text) => { said = text; })) {
          say(ready, `Claimed ${done} of ${keys.length}, then stopped. ${said}`);
          return;
        }
        done++;
      }
      say(ready, `Claimed ${done}: ${keys.join(", ")}.`, true);
    });
  });
}
""",
    keys={"ready": {"Shift+G": "Claim Until Full. Press it twice"}},
)
