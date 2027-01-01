"""The How Does This Work? page: ask how something works in your repos, follow up, and keep what you were taught."""

import time
from html import escape

from factory import lesson_code, recurring, sample_lessons, teaching
from factory.board_tab import LEARNING, Source, Step, Tab, Task, choice
from factory.board_views import markdown
from factory.store import read_halt


def _when(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def _status(note: teaching.Note) -> str:
    if teaching.waits(note):
        return "<span data-pending>Answering</span>"
    if "error" in note:
        return "Didn't Work"
    if note.get("stale"):
        return "Code Changed"
    return "Saved" if "saved" in note else "Not Saved"


def _stale(source: Source, note: teaching.Note) -> str:
    if "refresh" in note:
        return _pending(source, (teaching.REFRESH, note["id"], 0))
    failed = '<p class="problem">It could not be written again. Try once more.</p>' if "refresh_failed" in note else ""
    if not note.get("stale"):
        return failed
    changed = "; ".join(f"{repo}: {', '.join(files)}" for repo, files in note["stale"].items())
    again = "" if teaching.waits(note) else '<button type="button" data-refresh>Refresh</button>'
    return (
        f'<div class="stale"><p><b>Code Changed</b> Since this was written: {escape(changed)}.</p>{again}</div>{failed}'
    )


def _row(id: str, page: teaching.Page, asked: str, status: str) -> str:
    return (
        f'<tr data-row data-id="{id}" data-repo="{escape("|".join(page.repos))}" data-topic="{escape(page.topic)}">'
        f'<td><button type="button" class="open">{escape(page.title)}</button></td><td>{escape(page.topic)}</td>'
        f"<td>{escape(', '.join(page.repos))}</td><td>{asked}</td><td>{status}</td></tr>"
    )


def _listed(source: Source, note: teaching.Note) -> str:
    page = teaching.page_of(source.state, note["id"])
    page = page or teaching.Page(teaching.short(note["question"]), (), "", "")
    return _row(note["id"], page, _when(note["asked"]), _status(note))


def _table(rows: str) -> str:
    return (
        "<table><thead><tr><th>Title</th><th>Topic</th><th>Repos</th><th>Asked</th><th>Status</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def view(source: Source, now: float) -> str:
    notes = teaching.every(source.state)
    if not notes:
        return sample_lessons.NOTE + _table(_row(sample_lessons.ID, sample_lessons.PAGE, "", "Example"))
    return _table("".join(_listed(source, note) for note in notes))


def _example() -> str:
    page = sample_lessons.PAGE
    return (
        f'<div data-key="{sample_lessons.ID}" data-follow="" data-title="{escape(page.title)}">{sample_lessons.NOTE}'
        f'<h3>{escape(page.title)}</h3><p class="note">{escape(page.topic)} · {escape(", ".join(page.repos))}</p>'
        f"<blockquote>{escape(sample_lessons.QUESTION)}</blockquote>{markdown(page.body)}<h4>Follow-up Questions</h4>"
        f'<div class="asked"><blockquote>{escape(sample_lessons.FOLLOW_UP)}</blockquote>'
        f"{markdown(sample_lessons.ANSWER)}</div></div>"
    )


def _pending(source: Source, job: tuple[str, str, int]) -> str:
    """What is said where an answer will be. `job` is (kind, note id, place of the follow-up)."""
    first = teaching.next_up(source.state)
    if read_halt(source.control).all:
        said = "Everything is halted. It is answered once you resume."
    elif first and (first.kind, first.note["id"], first.at) == job and recurring.running(source.state, teaching.TASK):
        said = "An agent is reading the code. This can take a few minutes; you can leave the page."
    else:
        said = "Waiting for a free agent."
    return f"<p data-pending>{said}</p>"


def _turn(source: Source, note: teaching.Note, at: int, turn: teaching.Turn) -> str:
    if "answer" not in turn:
        after = _pending(source, (teaching.FOLLOW, note["id"], at))
    elif turn.get("failed"):
        after = f'<p class="problem">{escape(turn["answer"])}</p>'
    else:
        after = markdown(lesson_code.linked(turn["answer"], note))
        if turn.get("changed"):
            after += '<p class="note">The page above now includes this.</p>'
        elif turn.get("add") == teaching.WANTED:
            after += _pending(source, (teaching.ADD, note["id"], at))
        elif not teaching.waits(note):
            failed = turn.get("add") == teaching.FAILED
            why = '<p class="problem">It could not be added. Try again.</p>' if failed else ""
            after += f'{why}<p><button type="button" data-add="{at}">Add to Page</button></p>'
    return f'<div class="asked" data-key="turn-{at}"><blockquote>{escape(turn["question"])}</blockquote>{after}</div>'


def note(source: Source, now: float) -> str:
    """One lesson, asked for as note/<its id>."""
    if source.key == sample_lessons.ID:
        return _example()
    found = teaching.read(source.state, source.key)
    if not found:
        return '<div data-key="gone"><p>This lesson was deleted.</p></div>'
    page = teaching.page_of(source.state, found["id"])
    title = page.title if page else teaching.short(found["question"])
    about = [page.topic, ", ".join(page.repos)] if page else []
    about.append(f"asked {_when(found['asked'])}")
    save = ""
    if page:
        save = (
            f'<b class="saved">Saved {_when(found["saved"])}</b>'
            if "saved" in found
            else '<button type="button" data-save data-hot="Shift+S">Save Page</button>'
        )
    if "error" in found:
        body = f'<p class="problem">{escape(found["error"])}</p>'
    elif page:
        body = markdown(lesson_code.linked(page.body, found))
    else:
        body = _pending(source, (teaching.ASK, found["id"], 0))
    asked = "".join(_turn(source, found, at, turn) for at, turn in enumerate(found["turns"]))
    follow = "saved" if "saved" in found else "open"
    follow = follow if page and not teaching.waits(found) else ""
    return (
        f'<div data-key="{found["id"]}" data-follow="{follow}" data-title="{escape(title)}">'
        f"<h3>{escape(title)}</h3>"
        f'<p class="note">{escape(" · ".join(one for one in about if one))}</p>'
        f'<p class="calls">{save}<button type="button" data-forget data-hot="Shift+D">Delete</button></p>'
        f"{_stale(source, found)}<blockquote>{escape(found['question'])}</blockquote>{body}"
        + (f"<h4>Follow-up Questions</h4>{asked}" if asked else "")
        + "</div>"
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
        '<form class="ask-teach"><span class="field question"><textarea rows="2" required maxlength="4000"'
        ' data-hot="A" aria-keyshortcuts="A" aria-label="Your Question"'
        ' placeholder="How does sign-in work between portal and billing? Name the repos if you know them"></textarea>'
        '<kbd>A</kbd></span><button>Teach Me</button><p role="status"></p>'
        '<p class="hint">An agent reads what is pushed to your repos, and changes nothing.</p></form>'
        '<div class="tabs" role="tablist"><button type="button" role="tab" data-show="list" data-hot="L">All Lessons'
        '</button><button type="button" role="tab" data-show="lesson" data-hot="V" hidden></button></div>'
        '<div class="panel list" role="tabpanel"><div class="filters">'
        + choice("Repo", "R", '<option value="">Any Repo</option>', ' data-match="repo"')
        + choice("Topic", "E", '<option value="">Any Topic</option>', ' data-match="topic"')
        + '</div><div class="found"></div></div>'
        '<div class="panel one" role="tabpanel" hidden><div class="lesson"></div><p role="status"></p>'
        '<form class="follow" hidden><span class="field question"><textarea rows="2" required maxlength="4000"'
        ' data-hot="F" aria-keyshortcuts="F" aria-label="Follow-up Question"'
        ' placeholder="Ask a follow-up. Enter asks, Shift+Enter starts a new line"></textarea><kbd>F</kbd></span>'
        '<button>Ask</button><p role="status"></p><p class="hint"></p></form></div>'
    ),
    style="""
.tab#teach form { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 8px; margin-bottom: 12px; }
.tab#teach form .question { flex: 1 1 280px; min-width: 0; }
.tab#teach textarea { box-sizing: border-box; width: 100%; padding: 6px 8px; font: inherit; resize: vertical; }
.tab#teach form p { flex-basis: 100%; margin: 0; }
.tab#teach [role=status]:empty { display: none; }
.tab#teach .hint, .tab#teach .note, .tab#teach .none { color: var(--dim); font-size: 13px; }
.tab#teach .tabs { display: flex; gap: 4px; margin-bottom: 12px; border-bottom: 1px solid var(--line); }
.tab#teach .tabs button { max-width: 60%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  border-bottom: 0; border-radius: 6px 6px 0 0; color: var(--dim); }
.tab#teach .tabs [aria-selected=true] { color: inherit; font-weight: 600; box-shadow: inset 0 -3px var(--blue); }
.tab#teach .filters { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.tab#teach .list { overflow-x: auto; }
.tab#teach .open { padding: 0; border: 0; background: none; color: var(--blue); text-align: left; }
.tab#teach .panel.one { max-width: 900px; overflow-wrap: anywhere; }
.tab#teach .lesson > div > h3 { margin: 0 0 4px; font-size: 19px; }
.tab#teach .lesson [data-md] h2 { margin: 20px 0 6px; font-size: 16px; }
.tab#teach .lesson [data-md] h3 { margin: 12px 0 6px; font-size: 14px; }
.tab#teach .lesson .calls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.tab#teach .lesson .saved { color: var(--green); }
.tab#teach .lesson blockquote { margin: 8px 0 16px; padding: 6px 12px; border-left: 3px solid var(--blue);
  white-space: pre-wrap; }
.tab#teach .lesson h4 { margin: 24px 0 8px; padding-top: 12px; border-top: 1px solid var(--line); }
.tab#teach .problem { color: var(--failed); }
.tab#teach .stale { margin: 0 0 14px; padding: 10px 14px; border: 1px solid var(--needs); border-radius: 6px; }
.tab#teach .stale p { margin: 0 0 8px; }
.tab#teach .stale b { margin-right: 8px; color: var(--needs); }
""",
    script="""
{
  const page = document.querySelector("#teach"), ask = page.querySelector(".ask-teach");
  const follow = page.querySelector(".follow"), found = page.querySelector(".found");
  const list = page.querySelector(".panel.list"), one = page.querySelector(".panel.one");
  const lesson = one.querySelector(".lesson"), opened = page.querySelector("[data-show=lesson]");
  let chosen = localStorage.getItem("lesson"), tab = localStorage.getItem("lesson-tab"), shown = null;
  const reload = () => tables.find((table) => table.page === page).load();
  const send = (form, request) => call(form, "", `teach ${JSON.stringify(request)}`);
  function choose(id, where) {
    if (id !== chosen) {
      follow.querySelector("textarea").value = "";
      follow.hidden = true;
      lesson.replaceChildren();
      shown = null;
    }
    chosen = id;
    tab = where;
    localStorage.setItem("lesson", chosen ?? "");
    localStorage.setItem("lesson-tab", tab);
  }
  function layout() {
    const reading = tab === "lesson" && Boolean(chosen);
    list.hidden = reading;
    one.hidden = !reading;
    opened.hidden = !chosen;
    for (const button of page.querySelectorAll("[role=tab]")) {
      button.setAttribute("aria-selected", String((button.dataset.show === "lesson") === reading));
    }
  }
  async function show() {
    layout();
    const id = chosen;
    if (!id) return;
    const text = await look(`note/${id}`);
    if (text === null || chosen !== id || text === shown) return;
    const fresh = document.createElement("template");
    fresh.innerHTML = shown = text;
    fill(lesson, document.importNode(fresh.content, true));
    const about = lesson.firstElementChild.dataset;
    set(opened, "textContent", about.title ?? "Lesson");
    follow.hidden = !about.follow;
    set(follow.querySelector(".hint"), "textContent", about.follow === "saved"
      ? "The page is saved. An answer stays below it unless you add it to the page."
      : "An answer may update the page. Save Page keeps it as it is.");
  }
  function fillChoices() {
    const rows = [...found.querySelectorAll("[data-row]")];
    for (const select of page.querySelectorAll("[data-match]")) {
      const names = [...new Set(rows.flatMap((row) => row.dataset[select.dataset.match].split("|")))]
        .filter(Boolean).sort();
      const picked = select.value;
      select.replaceChildren(select.options[0], ...names.map((name) => new Option(name)));
      select.value = names.includes(picked) ? picked : "";
    }
    if (chosen && !rows.some((row) => row.dataset.id === chosen)) choose(null, "list");
    show();
  }
  new MutationObserver(fillChoices).observe(found, {childList: true});
  found.addEventListener("click", (event) => {
    const row = event.target.closest("[data-id]");
    if (!row) return;
    choose(row.dataset.id, "lesson");
    show();
  });
  page.querySelector("[role=tablist]").addEventListener("click", (event) => {
    const button = event.target.closest("[role=tab]");
    if (!button) return;
    choose(chosen, button.dataset.show);
    show();
  });
  for (const form of [ask, follow]) {
    form.querySelector("textarea").addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
      event.preventDefault();
      form.requestSubmit();
    });
  }
  ask.addEventListener("submit", (event) => {
    event.preventDefault();
    const question = ask.querySelector("textarea"), typed = question.value;
    once(ask, async () => {
      if (!await send(ask, {do: "ask", question: typed})) return;
      if (question.value === typed) question.value = "";
      await reload();
      const newest = found.querySelector("[data-id]");
      if (newest) choose(newest.dataset.id, "lesson");
      await show();
    });
  });
  follow.addEventListener("submit", (event) => {
    event.preventDefault();
    const question = follow.querySelector("textarea"), typed = question.value, id = chosen;
    once(follow, async () => {
      if (!await send(follow, {do: "follow", id, question: typed})) return;
      if (question.value === typed) question.value = "";
      await reload();
      await show();
    });
  });
  lesson.addEventListener("click", (event) => {
    const button = event.target.closest("[data-save], [data-forget], [data-add], [data-refresh]");
    if (!button) return;
    const id = lesson.firstElementChild.dataset.key;
    let request = {do: "save", id};
    if (button.matches("[data-add]")) request = {do: "add", id, turn: Number(button.dataset.add)};
    if (button.matches("[data-refresh]")) {
      if (lesson.querySelector(".saved") && !sure(button, "Replace Saved Page")) return;
      request = {do: "refresh", id};
    }
    if (button.matches("[data-forget]")) {
      if (!sure(button, "Delete")) return;
      request = {do: "delete", id};
    }
    once(one, async () => {
      if (!await send(one, request)) return;
      await reload();
      await show();
    });
  });
  page.fromElsewhere = (event, from) => {
    const button = event.target.closest("[data-open], [data-ask]");
    if (!button) return;
    once(from, async () => {
      let id = button.dataset.open;
      if (!id && !await send(from, {do: "ask", question: button.dataset.ask, about: button.dataset.about})) return;
      location.hash = "teach";
      await reload();
      id ??= found.querySelector("[data-id]")?.dataset.id;
      if (id) choose(id, "lesson");
      await show();
    });
  };
  setInterval(async () => {
    if (page.hidden || !page.querySelector("[data-pending]")) return;
    await reload();
    await show();
  }, 2000);
  layout();
}
""",
    keys={
        "teach": {
            "A": "Types a new question. Enter asks it",
            "F": "Types a follow-up to the lesson shown",
            "L, V": "Shows all lessons, or the open one",
            "R, E": "Goes to Repo or Topic",
            "Shift+S": "Saves the page shown",
            "Shift+D": "Deletes the lesson shown. Press it twice",
        }
    },
    tour=(
        Step(
            "teach",
            "How Does This Work?",
            "Ask how something works, in one repo or across several. An agent explains it with diagrams.",
            task=Task(
                "Type a question about your code.",
                "#teach textarea",
                on="input",
            ),
        ),
    ),
    deeper=(
        Step(
            "teach",
            "Finding a Lesson",
            "All Lessons lists what you were taught, with each one's topic and repos. Filter on either.",
            at="#teach .filters",
            order=10,
            opens=("#teach [data-show=list]",),
            unless="#teach .panel.list:not([hidden])",
        ),
        Step(
            "teach",
            "Follow Up and Save",
            "Under a lesson, ask a follow-up. Save Page keeps the page as it is: after that an answer goes into it "
            "only when you press Add to Page.",
            at=("#teach .follow:not([hidden])", "#teach .lesson"),
            order=20,
            opens=("#teach .open",),
            unless="#teach .follow:not([hidden])",
        ),
        Step(
            "teach",
            "When the Code Changes",
            "File names in a lesson open that code. If a file it names changes, the lesson says so, and Refresh writes "
            "it again from the code as it is now.",
            at="#teach .lesson",
            order=30,
            opens=("#teach .open",),
            unless="#teach .panel.one:not([hidden])",
        ),
    ),
)
