"""The To-Dos page: work that tickets left for later, from each repo's to-do files. Mark one complete with an MR."""

import datetime
import json
import re
from dataclasses import dataclass
from html import escape
from pathlib import Path

from factory import services, todo, todo_close
from factory.board_tab import TICKETS, Source, Step, Tab, Task, Things, choice
from factory.board_views import link, markdown
from factory.config import load_config
from factory.tracker import Scope
from factory.workspaces import source_of

ORDER = {"bug": 0, "check": 1, "debt": 2, "idea": 3}
MARKDOWN_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")


@dataclass(frozen=True)
class ToDo:
    repo: str
    path: Path
    ticket: str
    written: str
    heading: str
    fields: dict[str, str]

    @property
    def kind(self) -> str:
        return self.fields["Kind"]


def _read(repo: str, path: Path) -> list[ToDo]:
    """The to-dos of one file. Its format is checked first, so the parts are there."""
    text = path.read_text()
    if todo.problems(path.name, text):
        raise ValueError(path.name)
    top, *sections = re.split(r"^## ", text, flags=re.M)
    head = dict(re.findall(r"^- (\w+): (.+)$", top, re.M))
    found = []
    for section in sections:
        heading, _, body = section.partition("\n")
        parts = todo.LABEL.split(body)[1:]
        fields = {parts[i]: (parts[i + 1] + parts[i + 2]).strip() for i in range(0, len(parts), 3)}
        found.append(ToDo(repo, path, head["Ticket"], head["Written"], heading.strip(), fields))
    return found


def _all(source: Source) -> tuple[list[ToDo], list[str]]:
    """(the to-dos, the files that can't be read) of the repos in [scope]."""
    root = source.tickets.absolute().parent
    found: list[ToDo] = []
    damaged = []
    for repo in sorted(Scope.from_config(load_config(source.config).get("scope")).repos):
        clone = source_of(root, repo)
        for path in sorted((clone / todo.FOLDER).glob("*_TODO.md")) if clone else []:
            try:
                found += _read(repo, path)
            except (OSError, ValueError):
                damaged.append(f"{repo}: {path.name}")
    return sorted(found, key=lambda one: (ORDER[one.kind], -_day(one.written), one.heading)), damaged


def _day(written: str) -> int:
    try:
        return datetime.date.fromisoformat(written).toordinal()
    except ValueError:
        return 0


def _ticket(one: ToDo) -> dict[str, str]:
    """What New Ticket starts with."""
    fields = one.fields
    return {
        "title": one.heading[:120],
        "repo": one.repo,
        "what": f"{fields['What to do']}\n\n{fields['Why it matters']}\n\nWhere: {fields['Where']}",
        "done": f"{fields['Done when']}\nIts section in `{todo.FOLDER}/{one.path.name}` is deleted.",
    }


def _row(one: ToDo) -> str:
    return todo_close.row(one.repo, one.path.name, one.heading)


def things(source: Source, now: float) -> Things | None:
    return {_row(one): {_row(one): one.kind} for one in _all(source)[0]}


def _closing(one: ToDo, closed: todo_close.Closed | None, no_mr: bool) -> str:
    """The buttons that open an MR to take it out, and the MR that already does."""
    if no_mr:
        return ""
    asked = {"repo": one.repo, "file": one.path.name, "heading": one.heading}
    buttons = "".join(
        f' <button type="button" data-finish="{escape(json.dumps({**asked, "how": how}))}">{name}</button>'
        for how, name in ((todo_close.DONE, "Mark Complete"), (todo_close.DELETE, "Delete"))
    )
    if not closed:
        return buttons
    said = todo_close.SAID[closed["how"]]
    if not closed["url"]:
        return f'<p class="closing">{said}. {todo_close.MADE_UP}</p>'
    where = link(f"MR {closed['number']}", closed["url"])
    return (
        f'{buttons}<p class="closing">{said} in {where}. It leaves this list once that is merged and pulled here.</p>'
    )


def _item(one: ToDo, closing: str) -> str:
    named = MARKDOWN_LINK.fullmatch(one.ticket)
    source = f"From {link(named[1], named[2])}" if named else "From no ticket"
    more = "".join(
        f"<dt>{name}</dt><dd>{markdown(said)}</dd>"
        for name, said in one.fields.items()
        if name not in ("What to do", "Kind")
    )
    return (
        f'<li data-row data-thing="{escape(_row(one))}" data-kind="{one.kind}"'
        f' data-repo="{escape(one.repo)}"><h3><b>{one.kind.title()}</b>'
        f" {markdown(one.heading, 'bdi', inline=True)}"
        f"<span>{escape(one.repo)}</span></h3>{markdown(one.fields['What to do'])}"
        f'<p class="note">{source}, {escape(one.written)}</p><details><summary>Why, Where and When It Is Done</summary>'
        f"<dl>{more}<dt>File</dt><dd><code>{escape(one.path.name)}</code></dd></dl></details>"
        f'<button type="button" data-ticket="{escape(json.dumps(_ticket(one)))}">Make Ticket</button>{closing}<p'
        ' role="status"></p></li>'
    )


def view(source: Source, now: float) -> str:
    found, damaged = _all(source)
    wrong = "".join(
        f'<p class="problem">Can\'t be read: {escape(name)}. factory.todo check says why.</p>' for name in damaged
    )
    closed = todo_close.read(source.state)
    no_mr = set(services.branch_only(load_config(source.config)))
    listed = "".join(_item(one, _closing(one, closed.get(_row(one)), one.repo in no_mr)) for one in found)
    return wrong + (f"<ul>{listed}</ul>" if found else "<p>No ticket left anything for later.</p>")


TAB = Tab(
    group=TICKETS,
    place=20,
    name="todos",
    title="To-Dos",
    icon='<path d="M4 6l1.5 1.5L8 5M4 12l1.5 1.5L8 11M4 18l1.5 1.5L8 17"/><path d="M12 6h8M12 12h8M12 18h8"/>',
    view=view,
    things=things,
    bar=choice(
        "Kind",
        "E",
        '<option value="">Any Kind</option>'
        + "".join(f'<option value="{kind}">{kind.title()}</option>' for kind in ORDER),
        ' data-match="kind"',
        "field when",
    )
    + choice("Repo", "R", '<option value="">Any Repo</option>', ' data-match="repo"'),
    style="""
#todos ul { margin: 0; padding: 0; list-style: none; }
#todos li { margin-bottom: 10px; padding: 12px 14px; background: var(--card); border: 1px solid var(--line);
  border-left: 4px solid var(--dim); border-radius: 6px; overflow-wrap: anywhere; }
#todos [data-kind=bug] { border-left-color: var(--failed); }
#todos [data-kind=check] { border-left-color: var(--needs); }
#todos [data-kind=idea] { border-left-color: var(--blue); }
#todos h3 { display: flex; gap: 10px; margin: 0 0 4px; font-size: 14px; }
#todos h3 b { flex: none; color: var(--dim); }
#todos h3 span { margin-left: auto; color: var(--dim); font-weight: normal; }
#todos p { margin: 4px 0; }
#todos .note { color: var(--dim); font-size: 13px; }
#todos dl { display: grid; grid-template-columns: auto 1fr; gap: 6px 16px; margin: 8px 0; }
#todos dt { color: var(--dim); }
#todos dd { margin: 0; }
.tab#todos .closing { color: var(--green); }
.tab#todos [role=status]:empty { display: none; }
#todos button { margin-top: 8px; padding: 4px 12px; font-size: 13px; }
""",
    script="""
{
  const page = document.querySelector("#todos"), form = document.querySelector("#new-ticket form");
  const repos = page.querySelector("[data-match=repo]");
  new MutationObserver(() => {
    const picked = repos.value, rows = [...page.querySelectorAll("[data-row]")];
    const names = new Set(rows.map((row) => row.dataset.repo));
    repos.replaceChildren(repos.options[0], ...[...names].sort().map((name) => new Option(name)));
    repos.value = names.has(picked) ? picked : "";
    for (const button of page.querySelectorAll("[data-ticket]")) button.hidden = !form;
  }).observe(page.querySelector(".found"), {childList: true});
  page.addEventListener("click", (event) => {
    const button = event.target.closest("[data-finish]");
    if (!button) return;
    const request = JSON.parse(button.dataset.finish), item = button.closest("li");
    if (!sure(button, request.how === "delete" ? "Delete" : "Mark Complete")) return;
    once(item, async () => {
      if (await call(item, "", `todo ${JSON.stringify(request)}`)) {
        await tables.find((table) => table.page === page).load();
      }
    });
  });
  page.addEventListener("click", async (event) => {
    const given = event.target.dataset.ticket;
    if (!given) return;
    const asked = JSON.parse(given);
    location.hash = "ready";
    ready.querySelector(".new").click();
    for (let i = 0; i < 50 && !form.closest("dialog").open; i++) await new Promise((done) => setTimeout(done, 100));
    for (const [name, value] of Object.entries(asked)) form.elements[name].value = value;
  });
}
""",
    keys={"todos": {"E, R": "Goes to Kind or Repo"}},
    tour=(
        Step(
            "todos",
            "To-Dos",
            "Make Ticket gives one to an agent. Mark Complete and Delete open an MR that takes it off the list.",
            task=Task(
                "Open the details of a to-do.",
                "#todos summary",
            ),
        ),
    ),
    deeper=(
        Step(
            "todos",
            "Sorting To-Dos",
            "Show only bugs, checks, debt or ideas, or only one repo's.",
            at="#todos [aria-label=Kind], #todos [aria-label=Repo]",
            task=Task(
                "Show only one kind.",
                "#todos [aria-label=Kind]",
                on="change",
            ),
        ),
    ),
)
