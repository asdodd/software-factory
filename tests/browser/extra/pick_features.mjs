// Pick Features: what is switched off is gone after the reload, and can come back.
import {drive, wait} from "../page.mjs";

const script = "window.copied = []; Object.defineProperty(navigator, 'clipboard', {value: {writeText: async (text) => { window.copied.push(text); }}});";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, problems}) => {
  const setUp = "window.box = document.querySelector('#features'); window.one = (name) => box.querySelector(`[name=${name}]`); true";
  await js(setUp); await press("p");
  await until("P opens the list, all switched on", "box.open && box.querySelectorAll('input').length > 15 && [...box.querySelectorAll('input')].every((i) => i.checked)"); await shot("pick-features");
  await same("it doesn't offer to remove itself", "one('extra_pick_features')", null);
  await js("one('tab_todos').click(); one('extra_new_ticket').click()"); await press("c");
  await until("C copies the picks", "copied.length === 1 && /Drop:\\n- To-Dos page \\(tab_todos\\)\\n- New Ticket.*\\(extra_new_ticket\\)$/.test(copied[0])"); 
  check("with what stays", await js("copied[0].startsWith('Keep:\\n- Activity page (tab_activity)')"), await js("copied[0]"));
  await js("window.before = true"); await press("S", 8);
  await until("Shift+S saves, and the board starts again", "window.before === undefined && document.querySelectorAll('article').length > 0"); await js(setUp);
  await same("the page and the button are gone", "document.querySelector('[data-page=todos]') + String(document.querySelector('#ready .new'))", "nullnull");
  await press("p"); await until("the list remembers", "box.open && one('tab_todos')?.checked === false && one('tab_activity').checked");
  await js("one('tab_todos').click(); one('extra_new_ticket').click(); window.before = true"); await press("S", 8);
  await until("and all can come back", "window.before === undefined && document.querySelector('[data-page=todos]') && document.querySelector('#ready .new')");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {script});
