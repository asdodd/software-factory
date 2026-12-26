"""Ready but Not Listed: below Up Next, the ready tickets it leaves out, and what each one lacks."""

from html import escape

from factory.board_tab import UP_NEXT, Extra, Source
from factory.board_views import link
from factory.store import read_up_next


def _left_out(source: Source, now: float) -> str:
    found = read_up_next(source.state).get("left_out", [])
    if not found:
        return ""
    rows = "".join(
        f"<li>{link(t['key'], t['url'])} {escape(t['title'])}. <b>{escape(t['why'])}</b></li>" for t in found
    )
    return f"<h3>Ready, but Not Listed</h3><ul>{rows}</ul>"


EXTRA = Extra(
    area=UP_NEXT,
    views={"left-out": _left_out},
    style="""
.left-out { margin: 20px 0 0; padding: 0 10px; color: var(--dim); }
.left-out h3 { margin: 0 0 6px; color: var(--ink); font-size: 14px; }
.left-out ul { margin: 0; padding: 0 0 0 18px; }
.left-out li { margin: 4px 0; overflow-wrap: anywhere; }
.left-out b { color: var(--needs); font-weight: normal; }
""",
    script="""
{
  const box = make("div", {className: "left-out"});
  ready.append(box);
  let last = "";
  tables.push({page: ready, draw() {}, onKey: () => false, load: async () => {
    const text = await look("left-out");
    if (text !== null && text !== last) box.innerHTML = last = text;
  }});
}
""",
)
