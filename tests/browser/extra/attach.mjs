// Attach, in a ticket's full context.
import {drive, wait} from "../page.mjs";

const script = "window.copied = []; Object.defineProperty(navigator, 'clipboard', {value: {writeText: async (text) => { window.copied.push(text); }}});";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, press, shot, problems}) => {
  await until("the cards are there", "[...document.querySelectorAll('article h3')].some((h) => h.textContent.startsWith('SIM-2:'))");
  await js("openContext('SIM-2'); true"); await until("the full context is open", "document.querySelector('#context').open");
  await js("document.activeElement.blur()"); await press("t");
  await until("T copies the command for this ticket", "copied.length === 1 && /^cd .+ && python3 -m factory attach SIM-2$/.test(copied[0])");
  await until("and says so", "document.querySelector('#context [role=status]').textContent.startsWith('Copied')"); await wait(400); await shot("attach");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {script});
