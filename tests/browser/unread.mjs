// The sidebar's counts of unread things, marking them read and unread, and that the drop-downs start closed.
import {drive, wait} from "./page.mjs";

const SHIFT = 8;

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({send, js, until, same, press, shot, problems, check}) => {
  const badge = (page) => `document.querySelector('nav [data-page=${page}] .badge').textContent`;
  const sum = (name) => `document.querySelector('[data-group="${name}"] > [data-fold] .badge').textContent`;
  const fresh = (page) => `document.querySelectorAll('#${page} [data-new]').length`;
  await until("the pages show how much is unread", `${badge("todos")} === "2" && ${badge("trouble")} === "1" && Number(${badge("recurring")}) > 1`);
  await same("every drop-down starts closed", "document.querySelectorAll('nav [data-fold][aria-expanded=true]').length", 0);
  await same("a closed one shows the sum of its pages", `Number(${sum("Tickets")}) === Number(${badge("todos")}) + Number(${badge("recurring")})`, true);
  await until("Dashboard counts the tickets that need you or may be stuck, not those to clean up", `document.querySelector('main article[data-stalled]') && ${badge("board")} === String(new Set([...document.querySelectorAll('main section')[0].querySelectorAll('article:not([data-kind=clean-up])'), ...document.querySelectorAll('main article[data-stalled]')]).size)`);
  await js("location.hash = 'todos'"); await until("unread rows say so in words", `${fresh("todos")} === 2 && getComputedStyle(document.querySelector('#todos [data-new] h3'), '::before').content === '"New"'`);
  await js("document.querySelector('#todos [data-thing] p').click()");
  await until("a click marks it read", `${badge("todos")} === "1" && ${fresh("todos")} === 1`);
  await press("V", SHIFT); await until("its hot key marks it unread again", `${badge("todos")} === "2"`);
  await press("V", SHIFT); await until("and read", `${badge("todos")} === "1"`);
  const again = "document.querySelector('#todos [data-thing]:not([data-new]) button.unread')";
  await same("only a read row has the button", "[...document.querySelectorAll('#todos button.unread')].filter((one) => one.getClientRects().length).length", 1);
  await same("which fits its line, so no row moves", "[...document.querySelectorAll('#todos h3')].map((one) => one.offsetHeight).filter((high, n, all) => high !== all[0]).length", 0);
  await shot("unread-button");
  await js(`${again}.click()`); await until("a row's own button marks it unread", `${badge("todos")} === "2"`);
  await js("document.querySelector('#todos [data-thing] p').click()"); await until("and a click reads it again", `${badge("todos")} === "1"`);
  await press("ArrowDown"); await press("V", SHIFT); await until("the arrows select another", `${badge("todos")} === ""`);
  await press("V", SHIFT); await until("which can be unread too", `${badge("todos")} === "1"`);
  await press("E", SHIFT); await until("all can be marked read", `${badge("todos")} === "" && ${fresh("todos")} === 0`);
  await wait(6500); await same("and they stay read", badge("todos"), "");
  await send("Page.reload"); await wait(1500);
  await until("also after a reload", `${badge("trouble")} === "1" && ${badge("todos")} === ""`);
  await same("which shows the page of a closed drop-down", "location.hash + document.querySelectorAll('nav [data-fold][aria-expanded=true]').length + getComputedStyle(document.querySelector('[data-group=Tickets] > [data-fold]')).fontWeight", "#todos0600");
  await js("location.hash = 'recurring'"); await until("Recurring Tasks has rows", `${fresh("recurring")} > 1`);
  const before = await js(badge("recurring"));
  await press("ArrowDown"); await press("V", SHIFT); await until("its selected one is marked", `Number(${badge("recurring")}) === ${before} - 1`);
  await shot("unread-recurring");
  await js("document.querySelector('#recurring [data-thing]:not([data-new]) button.unread').click()");
  await until("Recurring Tasks has the button too", `Number(${badge("recurring")}) === ${before}`);
  check("no errors on the page", !problems.length, problems.join("; "));
});
