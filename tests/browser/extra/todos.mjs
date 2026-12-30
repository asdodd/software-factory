// The To-Dos page: its list, the drop-downs, and a ticket made from one.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, problems}) => {
  await js(`window.shown = () => [...document.querySelectorAll("#todos [data-row]")].filter((r) => r.offsetHeight);
    window.pick = (label, value) => { const s = document.querySelector("#todos [aria-label=" + label + "]"); s.value = value; s.dispatchEvent(new Event("input", {bubbles: true})); return true; }`);
  await js("document.querySelector('[data-page=todos]').click()");
  await until("both to-dos are listed, the bug first", "shown().map((r) => r.dataset.kind).join() === 'bug,debt'");
  await shot("todos");
  await js("pick('Repo', 'portal')"); await same("Repo leaves one", "shown().length", 1);
  await js("pick('Kind', 'bug')"); await same("both drop-downs count", "shown().length", 0);
  await js("pick('Kind', ''); pick('Repo', '')"); await same("and give them back", "shown().length", 2);
  await press("r"); await same("R goes to Repo", "document.activeElement.getAttribute('aria-label')", "Repo"); await press("Escape");
  await js("window.press = (row, name) => { [...shown()[row].querySelectorAll('button:not(.unread)')].find((b) => b.textContent.endsWith(name)).click(); return true; }");
  await same("each can be marked complete or deleted", "[...shown()[1].querySelectorAll('button:not(.unread)')].map((b) => b.textContent).join()", "Make Ticket,Mark Complete,Delete");
  await js("press(1, 'Delete')"); await same("Delete asks first", "[...shown()[1].querySelectorAll('button:not(.unread)')].at(-1).textContent.length > 6 && !shown()[1].querySelector('.closing')", true);
  await js("press(1, 'Mark Complete')"); await js("press(1, 'Mark Complete')");
  await until("a practice board says that it opened no MR", "/^Marked complete\\. .*made up/.test(shown()[1].querySelector('.closing')?.textContent)", 15000);
  await shot("todos-closed");
  await js("shown()[0].querySelector('[data-ticket]').click()");
  await until("Make Ticket opens the form on Up Next, filled in", `(() => { const box = document.querySelector("#new-ticket"), f = box.querySelector("form").elements;
    return box.open && location.hash === "#ready" && f.title.value === "Round a refund the same way" && f.repo.value === "billing" && f.done.value.includes("_TODO.md"); })()`);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
