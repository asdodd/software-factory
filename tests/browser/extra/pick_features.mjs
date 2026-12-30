// Pick Features: what is switched off is gone after the reload, and can come back.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, problems}) => {
  const setUp = "window.box = document.querySelector('#features'); window.one = (name) => box.querySelector(`[name=${name}]`); true";
  await js(setUp); await js("document.querySelector('nav [title^=\"Pick Features\"]').click()");
  await until("its tab opens the list, all switched on", "!box.hidden && box.querySelectorAll('input[name]').length > 15 && [...box.querySelectorAll('input')].every((i) => i.checked)");
  await same("in drop-downs that start shut", "[...box.querySelectorAll('details')].map((d) => d.querySelector('b').textContent + d.open).join()", "Pagesfalse,Dashboardfalse,Up Nextfalse,Full Context of a Ticketfalse,Other Pagesfalse,The Whole Boardfalse");
  await js("window.next = [...box.querySelectorAll('details')][2]; next.querySelector('b').click(); next.querySelector('.whole').click()");
  await same("a drop-down's own box switches all of it off", "next.open + next.querySelector('span').textContent.replace(/of \\d+/, 'of') + one('extra_line_up').checked", "true0 of onfalse");
  await js("next.querySelector('.whole').click(); one('extra_line_up').click()"); await same("and shows when it is only some", "next.querySelector('.whole').indeterminate", true); await js("one('extra_line_up').click()"); await shot("pick-features");
  await same("it doesn't offer to remove itself", "one('tab_pick_features')", null);
  await js("one('tab_todos').click(); one('extra_new_ticket').click()");
  await same("the only button saves", "[...box.querySelectorAll('button')].map((b) => b.textContent).join()", "Save Picks");
  await js("window.before = true"); await press("S", 8);
  await until("Shift+S saves, and the board starts again", "window.before === undefined && document.querySelectorAll('article').length > 0"); await js(setUp);
  await same("the page and the button are gone", "document.querySelector('[data-page=todos]') + String(document.querySelector('#ready .new'))", "nullnull");
  await js("document.querySelector('nav [title^=\"Pick Features\"]').click()"); await until("the list remembers", "!box.hidden && one('tab_todos')?.checked === false && one('tab_activity').checked");
  await js("one('tab_todos').click(); one('extra_new_ticket').click(); window.before = true"); await press("S", 8);
  await until("and all can come back", "window.before === undefined && document.querySelector('[data-page=todos]') && document.querySelector('#ready .new')");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
