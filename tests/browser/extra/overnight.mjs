// Claim Overnight: asks first, claims by itself, and stops when told.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5", "--max-tickets", "9"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.form = document.querySelector('.overnight'); document.querySelector('[data-page=ready]').click()");
  await until("it is offered", "!form.hidden && document.querySelectorAll('#ready tbody tr').length === 2");
  await press("n", 8); await same("the first press asks", "form.querySelector('button').textContent", "Click Again to Start");
  await press("n", 8);
  await until("the second starts it", "/by itself until \\w+ 08:00/.test(form.textContent)"); await shot("overnight");
  await until("the factory claims what is ready", "document.querySelectorAll('#ready tbody tr').length === 0");
  await until("and offers to stop", "form.querySelector('button').textContent === 'Stop Claiming'");
  await press("n", 8);
  await until("which takes one press", "form.textContent.includes('You pick what is claimed')");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
