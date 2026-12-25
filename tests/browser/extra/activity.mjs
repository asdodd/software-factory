// The Activity page: its rows, the filter and the Show drop-down.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, same, press, shot, problems}) => {
  await js(`window.rows = () => [...document.querySelectorAll("#activity [data-row]")]; window.shown = () => rows().filter((r) => r.offsetHeight);
    window.pick = (value) => { const s = document.querySelector("#activity select"); s.value = value; s.dispatchEvent(new Event("input", {bubbles: true})); return true; }`);
  await js("document.querySelector('[data-page=activity]').click()");
  await until("what happened is listed", "shown().length > 3");
  await press("e"); await same("E goes to Show", "document.activeElement.getAttribute('aria-label')", "Show"); await press("Escape");
  await js("pick('Agent Runs')");
  await until("Show leaves one kind", "shown().length > 0 && shown().every((r) => r.dataset.kind === 'Agent Runs')");
  await js("pick(''); document.querySelector('#filter').value = 'nothing like this'; document.querySelector('#filter').dispatchEvent(new Event('input'))");
  await same("the filter hides the rest, days too", "shown().length + ' ' + [...document.querySelectorAll('#activity h3')].filter((h) => h.offsetHeight).length", "0 0");
  await shot("activity");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
