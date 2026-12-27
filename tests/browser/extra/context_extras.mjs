// View History and Quick Replies, in a ticket's full context.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.box = document.querySelector('#context'); window.text = box.querySelector('textarea'); window.uses = () => [...box.querySelectorAll('.use')].map((b) => b.textContent)");
  await until("the cards are there", "[...document.querySelectorAll('article h3')].some((h) => h.textContent.startsWith('SIM-2:'))");
  await js("openContext('SIM-2'); true"); await until("the replies are offered", "uses().length === 3");
  await js("box.querySelector('.use').click()");
  await same("one goes in the text box, and is not sent", "text.value", "Go ahead."); await wait(400); await shot("replies");
  await js("text.value = 'Use the <b>old</b> tax rate'; text.blur()"); await press("q");
  await same("Q saves what is typed, as text", "uses()[3]", "Use the <b>old</b> tax rate");
  await js("box.querySelector('.replies .x:not(.use)').click()"); await same("one can be removed", "uses().length", 3);
  await js("text.value = ''");
  await press("h");
  await until("H shows what happened to this ticket", "location.hash === '#activity' && !box.open && document.querySelectorAll('#activity [data-row]').length > 0");
  await until("and only that", "[...document.querySelectorAll('#activity [data-row]')].filter((r) => r.offsetHeight).every((r) => r.textContent.includes('SIM-2'))");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
