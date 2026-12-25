// Read Ticket on Up Next: its key, the text, and claiming from there.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "2", "--tickets", "8", "--max-tickets", "9"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.box = document.querySelector('#ticket'); window.rows = () => [...document.querySelectorAll('#ready tbody tr')]; document.querySelector('[data-page=ready]').click()");
  await until("each ticket can be read", "rows().length > 1 && document.querySelectorAll('#ready .read').length === rows().length");
  await press("v"); await wait(300); await same("V does nothing with no row selected", "box.open", false);
  await press("ArrowDown"); const key = await js("document.querySelector('#ready tr[aria-selected=true]').children[1].textContent"); await press("v");
  await until("V opens the selected one", `box.open && box.querySelector('h2').textContent === '${key}' && box.querySelector('.page h3')`); await wait(300); await shot("read-ticket");
  await press("C", 8);
  await until("Shift+C claims it from there", `!box.open && !rows().some((r) => r.children[1].textContent === '${key}')`);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
