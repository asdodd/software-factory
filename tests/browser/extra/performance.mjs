// The Performance page: its tiles, charts, table, and days or weeks.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, same, press, shot, problems}) => {
  await js(`window.page = document.querySelector("#performance"); window.seen = () => [...page.querySelectorAll("section")].filter((s) => s.offsetHeight).map((s) => s.dataset.by).join(); true`);
  await js("document.querySelector('[data-page=performance]').click()");
  await until("the tiles are filled", "Number(page.querySelector('.tiles b')?.textContent) > 0");
  await same("it starts by day", "seen()", "day");
  await same("a column for each day", "page.querySelector('[data-by=day] ol').children.length", 14);
  await same("the highest column fills the chart", "(() => { const c = page.querySelector('[data-by=day] ol'); return Math.max(...[...c.querySelectorAll('i')].map((i) => i.offsetHeight)) >= c.clientHeight - 1; })()", true);
  await same("a kit change is compared", "page.querySelectorAll('.kit tbody tr').length", 4);
  await shot("performance");
  await press("e"); await same("E goes to Group", "document.activeElement.getAttribute('aria-label')", "Group"); await press("Escape");
  await js("(() => { const s = page.querySelector('select'); s.value = 'week'; s.dispatchEvent(new Event('input', {bubbles: true})); page.querySelector('section[data-by=week] details').open = true; })()");
  await same("weeks take the place of days", "seen()", "week");
  await same("the table has a row for each week", "page.querySelectorAll('section[data-by=week] tbody tr').length", 12);
  await shot("performance-weeks");
  await same("nothing is wider than the page", "document.documentElement.scrollWidth <= innerWidth", true);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
