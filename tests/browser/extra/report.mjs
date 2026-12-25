// Copy Report on Completed Tickets: only what is shown, as text.
import {drive} from "../page.mjs";

const script = "window.copied = []; Object.defineProperty(navigator, 'clipboard', {value: {writeText: async (text) => { window.copied.push(text); }}});";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.rows = () => [...document.querySelectorAll('#done tbody tr')].filter((r) => !r.hidden); document.querySelector('[data-page=done]').click()");
  await until("the finished tickets are listed", "rows().length > 1");
  await press("c"); await until("C copies all of them", "copied.length === 1 && copied[0].match(/^- /gm).length === rows().length");
  await until("and says so", "/^Copied \\d+ tickets\\.$/.test(document.querySelector('#done [role=status]').textContent)"); await shot("report");
  const key = await js("rows()[0].children[1].textContent");
  await js(`{ const f = document.querySelector('#filter'); f.value = ${JSON.stringify(key)}; f.dispatchEvent(new Event('input')); }`);
  await press("c"); await until("with a filter, only what is shown", "copied.length === 2 && copied[1].match(/^- /gm).length === rows().length");
  check("with its name, and how it ended", await js(`/^(Merged|Closed Without Merge): \\d+ tickets?\\n- /.test(copied[1]) && copied[1].includes(${JSON.stringify(key)})`), await js("copied[1]"));
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {script});
