// The Rough Tickets page: what it names, and the filter.
import {drive} from "../page.mjs";

await drive(() => ["factory.local", "try", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, same, press, shot, problems}) => {
  await js("document.querySelector('[data-page=trouble]').click()");
  await until("the page says what it looked at", "/^From \\d+ tickets of the last 14 days/.test(document.querySelector('#trouble .note')?.textContent)");
  await shot("trouble");
  await until("each ticket can be looked into", "document.querySelectorAll('#trouble section [data-investigate]').length === document.querySelectorAll('#trouble section').length && document.querySelector('#trouble section')");
  await js("document.querySelector('[data-investigate]').click()");
  await until("a click asks for it", "/An agent will look into it/.test(document.querySelector('#trouble section').textContent)"); await shot("trouble-asked");
  await same("nothing is wider than the page", "document.documentElement.scrollWidth <= innerWidth", true);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
