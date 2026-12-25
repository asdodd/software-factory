// View Changes, from a ticket's full context.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, problems}) => {
  await js(`window.box = document.querySelector("#changes"); true`);
  await until("the cards are there", "[...document.querySelectorAll('article h3')].some((h) => h.textContent.startsWith('SIM-2:'))");
  await js("openContext('SIM-2'); true");
  await press("d");
  await until("D opens the changes", "box.open && box.querySelectorAll('details').length === 2");
  await same("they are counted", "box.querySelector('h3 span').textContent", "2 files, +10 \u22122");
  await wait(500); await shot("changes");
  await press("x"); await same("X closes them, not the context", "box.open + ' ' + document.querySelector('#context').open", "false true");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
