// The Settings page: its groups, and the filter.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--max-tickets", "9"], async ({js, check, until, same, shot, problems}) => {
  await js("window.shown = () => [...document.querySelectorAll('#settings [data-row]')].filter((r) => r.offsetHeight); document.querySelector('[data-page=settings]').click()");
  await until("the settings are listed", "shown().length > 15");
  await same("the most claimed tickets", "shown()[0].children[1].textContent", "9");
  await shot("settings");
  await js("document.querySelector('#filter').value = 'conflicts'; document.querySelector('#filter').dispatchEvent(new Event('input'))");
  await same("the filter leaves one, and its group", "shown().length + ' ' + [...document.querySelectorAll('#settings h3')].filter((h) => h.offsetHeight).length", "1 1");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
