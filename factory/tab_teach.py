"""The How Does This Work? page: ask about a repo, and keep what you were taught, with its diagrams."""

import json
import time
from html import escape

from factory import recurring, teaching
from factory.board_tab import LEARNING, Source, Step, Tab, Task, choice
from factory.board_views import markdown
from factory.config import load_config
from factory.store import read_halt
from factory.tracker import Scope
from factory.workspaces import source_of


def _repos(source: Source) -> list[str]:
    """The repos in [scope] that are here to be read."""
    root = source.tickets.absolute().parent
    named = Scope.from_config(load_config(source.config).get("scope")).repos
    return sorted(name for name in named if source_of(root, name))


def _when(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def _option(note: teaching.Note) -> str:
    state = " (not answered yet)" if teaching.waits(note) else " (didn't work)" if note.get("failed") else ""
    return f'<option value="{note["id"]}">{escape(note["title"])} · {escape(note["repo"])}{state}</option>'


def view(source: Source, now: float) -> str:
    notes = teaching.every(source.state)
    listed = (
        f'<p class="pick">{choice("Past Questions", "N", "".join(map(_option, notes)), " data-past")}'
        '<button type="button" data-forget data-hot="Shift+D">Delete</button></p>'
        if notes
        else '<p class="none">Nothing asked yet. What you are taught is kept here until you delete it.</p>'
    )
    return f'<div class="lessons" data-repos="{escape(json.dumps(_repos(source)))}">{listed}</div>'


def _standing(source: Source, note: teaching.Note) -> str:
    if read_halt(source.control).all:
        return "Everything is halted. It is explained once you resume."
    first = teaching.next_up(source.state)
    if first and first["id"] == note["id"] and recurring.running(source.state, teaching.TASK):
        return "An agent is reading the code. This can take a few minutes; you can leave the page."
    return "Waiting for a free agent."


def note(source: Source, now: float) -> str:
    """One lesson, asked for as note/<its id>."""
    found = teaching.read(source.state, source.key)
    if not found:
        return '<div data-key="gone"><p>This note was deleted.</p></div>'
    if teaching.waits(found):
        body = f"<p data-pending>{_standing(source, found)}</p>"
    elif found.get("failed"):
        body = f'<p class="problem">{escape(found["answer"])}</p>'
    else:
        body = markdown(found["answer"])
    return (
        f'<div data-key="{found["id"]}"><h3>{escape(found["title"])}</h3>'
        f'<p class="note">{escape(found["repo"])}, asked {_when(found["asked"])}</p>'
        f"<blockquote>{escape(found['question'])}</blockquote>{body}</div>"
    )


TAB = Tab(
    group=LEARNING,
    place=70,
    name="teach",
    title="How Does This Work?",
    icon=(
        '<circle cx="12" cy="12" r="9"/><path d="M9.3 9.2a2.8 2.8 0 1 1 3.9 2.9c-.9.4-1.2 1-1.2 2"/>'
        '<path d="M12 17.2v.1"/>'
    ),
    view=view,
    views={"note": note},
    body=(
        '<form class="ask-teach">'
        + choice("Repo to Ask About", "R", "")
        + '<span class="field question"><textarea rows="2" required maxlength="4000" data-hot="A"'
        ' aria-keyshortcuts="A" aria-label="Your Question"'
        ' placeholder="How does sign-in work? Enter asks, Shift+Enter starts a new line"></textarea><kbd>A</kbd></span>'
        '<button>Teach Me</button><p role="status"></p>'
        '<p class="hint">An agent reads what is pushed to the repo, and changes nothing.</p></form>'
        '<div class="found"></div><div class="lesson"></div>'
    ),
    style="""
.tab#teach .ask-teach { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 8px; margin-bottom: 12px; }
.tab#teach .ask-teach .question { flex: 1 1 280px; min-width: 0; }
.tab#teach .ask-teach textarea { box-sizing: border-box; width: 100%; padding: 6px 8px; font: inherit;
  resize: vertical; }
.tab#teach .ask-teach p { flex-basis: 100%; margin: 0; }
.tab#teach .ask-teach [role=status]:empty { display: none; }
.tab#teach .ask-teach .hint, #teach .lesson .note, #teach .none { color: var(--dim); font-size: 13px; }
.tab#teach .pick { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0 0 12px; }
.tab#teach .pick .field { flex: 0 1 460px; min-width: 0; }
.tab#teach .pick .field select { width: 100%; max-width: none; }
.tab#teach .lesson { max-width: 900px; margin: 0; padding: 0; background: none; border: 0; box-shadow: none;
  cursor: auto; overflow-wrap: anywhere; }
.tab#teach .lesson:empty { display: none; }
.tab#teach .lesson h3 { margin: 0 0 4px; font-size: 19px; }
.tab#teach .lesson blockquote { margin: 8px 0 16px; padding: 6px 12px; border-left: 3px solid var(--blue);
  white-space: pre-wrap; }
.tab#teach .lesson .problem { color: var(--failed); }
""",
    script="""
{
  const page = document.querySelector("#teach"), ask = page.querySelector(".ask-teach");
  const repo = ask.querySelector("select"), question = ask.querySelector("textarea");
  const found = page.querySelector(".found"), lesson = page.querySelector(".lesson");
  let chosen = localStorage.getItem("lesson"), shown = null;
  const past = () => found.querySelector("[data-past]");
  const reload = () => tables.find((table) => table.page === page).load();
  const send = (form, request) => call(form, "", `teach ${JSON.stringify(request)}`);
  async function show() {
    const id = past()?.value;
    if (!id) {
      lesson.replaceChildren();
      shown = null;
      return;
    }
    const text = await look(`note/${id}`);
    if (text === null || past()?.value !== id || text === shown) return;
    const fresh = document.createElement("template");
    fresh.innerHTML = shown = text;
    fill(lesson, document.importNode(fresh.content, true));
  }
  new MutationObserver(() => {
    const names = JSON.parse(found.querySelector("[data-repos]").dataset.repos);
    const picked = repo.value || localStorage.getItem("lesson-repo");
    repo.replaceChildren(...names.map((name) => new Option(name)));
    if (names.includes(picked)) repo.value = picked;
    ask.querySelector("button").disabled = !names.length;
    const list = past();
    if (list && [...list.options].some((one) => one.value === chosen)) list.value = chosen;
    show();
  }).observe(found, {childList: true});
  page.addEventListener("change", (event) => {
    if (event.target === repo) localStorage.setItem("lesson-repo", repo.value);
    if (event.target !== past()) return;
    chosen = event.target.value;
    localStorage.setItem("lesson", chosen);
    show();
  });
  question.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    ask.requestSubmit();
  });
  ask.addEventListener("submit", (event) => {
    event.preventDefault();
    const typed = question.value;
    once(ask, async () => {
      if (!await send(ask, {do: "ask", repo: repo.value, question: typed})) return;
      if (question.value === typed) question.value = "";
      chosen = null;
      localStorage.removeItem("lesson");
      await reload();
    });
  });
  found.addEventListener("click", (event) => {
    const button = event.target.closest("[data-forget]");
    if (!button || !sure(button, "Delete")) return;
    const id = past().value;
    once(ask, async () => {
      if (!await send(ask, {do: "delete", id})) return;
      chosen = null;
      await reload();
    });
  });
  setInterval(async () => {
    if (page.hidden || !lesson.querySelector("[data-pending]")) return;
    await reload();
    await show();
  }, 2000);
}
""",
    keys={
        "teach": {
            "R": "Goes to the repo to ask about",
            "A": "Types a question. Enter asks it",
            "N": "Goes to the past questions",
            "Shift+D": "Deletes the note shown. Press it twice",
        }
    },
    tour=(
        Step(
            "teach",
            "How Does This Work?",
            "Ask how something in a repo works. An agent explains it, with a diagram of its parts and one of its "
            "flow, and the answer is kept until you delete it.",
            task=Task(
                "Type a question about a repo.",
                "#teach textarea",
                on="input",
            ),
        ),
    ),
)
