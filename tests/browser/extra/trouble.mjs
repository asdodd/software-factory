// The Rough Tickets page: what it names, and the filter.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, same, press, shot, problems}) => {
  await js("document.querySelector('[data-page=trouble]').click()");
  await press("-"); await until("the page after the tenth has a key too", "document.querySelector('[data-page][data-hot=\"-\"]').getAttribute('aria-current') === 'page'");
  await js("document.querySelector('[data-page=trouble]').click()");
  await until("the page says what it looked at", "/^From \\d+ tickets of the last 14 days/.test(document.querySelector('#trouble .note')?.textContent)");
  await shot("trouble");
  await same("nothing is wider than the page", "document.documentElement.scrollWidth <= innerWidth", true);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
