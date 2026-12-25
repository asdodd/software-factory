// Remarks on a ticket's changes: by mouse and by keys, kept until sent, and sent as one message.
import {drive, wait} from "../page.mjs";

const script = `window.sent = []; const ask = window.fetch;
  window.fetch = (what, how) => { if (how?.method === "POST") window.sent.push(Object.fromEntries(how.body)); return ask(what, how); };`;

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, type, press, shot, problems}) => {
  await js(`window.box = document.querySelector("#changes"); window.line = (text) => [...box.querySelectorAll("pre > span")].find((s) => s.textContent.includes(text));
    window.said = () => box.querySelector(".send p").textContent; window.view = () => { document.querySelector("#context .see").click(); }; true`);
  await until("the cards are there", "[...document.querySelectorAll('article h3')].some((h) => h.textContent.startsWith('SIM-2:'))");
  await js("openContext('SIM-2'); view(); true"); await until("the changes are shown", "box.open && line('+')");
  await same("nothing to send yet", "box.querySelector('.send').hidden", true);
  const added = await js("[...box.querySelectorAll('pre > .add')][0].textContent.trim()");
  await js("box.querySelector('pre > .add').click()"); await until("a click on a line asks", "document.activeElement.matches('#changes .remark input')");
  await type("Round <b>once</b>, at the end"); await press("Enter");
  await same("it is kept, as text, and not sent", "said() + sent.length + box.querySelector('.remark p').textContent", "1 remark, not sent yet0Round <b>once</b>, at the end");
  await press("ArrowDown"); await press("m"); await until("the arrows and M ask about the next line", "document.activeElement.matches('#changes .remark input')");
  await type("And name it"); await press("Enter"); await same("both wait", "said()", "2 remarks, not sent yet"); await shot("remarks");
  await js("box.querySelector('[data-close]').click(); view(); true"); await wait(300);
  await until("they are back after closing", "box.open && box.querySelectorAll('pre .remark').length === 2 && said() === '2 remarks, not sent yet'");
  await press("S", 8); await until("Shift+S sends one message", "sent.length === 1 && box.querySelector('.send').hidden");
  const {key, line} = await js("sent[0]"); const rows = line.split("\n");
  check("to its agent, with file, line and code", key === "SIM-2" && rows.length === 3 && rows[1].startsWith("- invoice.py:") && rows[1].includes(added.slice(0, 20)) && rows[1].endsWith(": Round <b>once</b>, at the end"), line);
  await same("and they are gone from the page", "box.querySelectorAll('.remark').length", 0);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {script});
