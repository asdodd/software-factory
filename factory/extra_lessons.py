"""Lessons for the Kit: shows on Recurring Tasks how many lessons wait and when a run collects them."""

from html import escape

from factory import lessons, recurring
from factory.board_tab import OTHER_PAGES, Extra, Source
from factory.board_views import _when
from factory.config import load_config


def _lessons(source: Source, now: float) -> str:
    hours = load_config(source.config)["supervisor"]["lesson_hours"]
    count = len(lessons.waiting(source.state))
    run = recurring.read_run(source.state, lessons.TASK)
    said = [f"{count} lesson{' is' if count == 1 else 's are'} waiting." if count else "No lessons are waiting."]
    at = lessons.next_run(source.state, hours)
    if recurring.running(source.state, lessons.TASK):
        said.append("Running now.")
    elif not hours:
        said.append("Lesson runs are off. Turn them on in Settings.")
    elif at is None:
        said.append("No run is due.")
    elif at <= now:
        said.append("Next run when an agent is free.")
    else:
        said.append(f"Next run {_when(at)}.")
    rows = "".join(f"<p>{line}</p>" for line in said)
    if run.get("error"):
        rows += f'<p class="problem">Last run failed: {escape(run["error"])}</p>'
    return f"<h3>Lessons for the Kit</h3>{rows}"


EXTRA = Extra(
    area=OTHER_PAGES,
    page="recurring",
    views={"lessons": _lessons},
    style="""
.lessons { margin: 0 0 16px; overflow-wrap: anywhere; }
.lessons h3 { margin: 0 0 6px; font-size: 14px; }
.lessons p { margin: 4px 0; }
""",
    script="""
{
  const box = make("div", {className: "lessons"});
  recurring.querySelector(".found").before(box);
  let last = "";
  tables.push({page: recurring, draw() {}, onKey: () => false, load: async () => {
    const text = await look("lessons");
    if (text !== null && text !== last) box.innerHTML = last = text;
  }});
}
""",
)
