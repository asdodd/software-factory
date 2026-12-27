// Line Up on Up Next: its key, the order, and that the factory claims from the line by itself.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "2", "--tickets", "8", "--max-tickets", "9"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.keys = () => [...document.querySelectorAll('#ready tbody tr')].map((r) => r.children[1].textContent); window.line = () => document.querySelector('.lined'); window.button = (key) => document.querySelector(`#ready [data-line='${key}']`); document.querySelector('[data-page=ready]').click()");
  await until("each ticket can be lined up", "keys().length > 1 && document.querySelectorAll('#ready .line').length === keys().length");
  await press("L", 8); await wait(300); await same("Shift+L does nothing with no row selected", "line().hidden", true);
  await js("window.held = document.querySelector('#claimed').textContent; true");
  await press("ArrowDown"); const key = await js("document.querySelector('#ready tr[aria-selected=true]').children[1].textContent"); await press("L", 8);
  await until("Shift+L lines the selected one up", `!line().hidden && line().textContent.startsWith('In line: ${key}') && button('${key}')?.textContent === 'Leave the Line' || !keys().includes('${key}')`); await shot("line-up");
  await until("the factory claims it by itself", `!keys().includes('${key}')`);
  await until("and it leaves the line", "line().hidden");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
