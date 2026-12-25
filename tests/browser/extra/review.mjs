// The To Review page: what is ready, and its changes one click away.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, same, shot, problems}) => {
  await js("document.querySelector('[data-page=review]').click(); window.row = (key) => [...document.querySelectorAll('#review [data-row]')].find((r) => r.textContent.includes(key)); true");
  await until("a ticket that is ready is there, with its size", "row('SIM-21:') === undefined && row('SIM-21')?.querySelector('b').textContent === 'Small'"); await shot("review");
  await until("and what to look at", "row('SIM-21').textContent.includes('No test changed')");
  await same("nothing is wider than the page", "document.documentElement.scrollWidth <= innerWidth", true);
  await js("row('SIM-21').querySelector('button').click()");
  await until("View Changes opens them over its full context", "document.querySelector('#changes')?.open && document.querySelector('#context').dataset.key === 'SIM-21' && document.querySelector('#changes').textContent.includes('tax.py')");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
