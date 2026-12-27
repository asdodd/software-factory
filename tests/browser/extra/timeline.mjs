// The Timeline page: its ranges, what a bar says, and the filter.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, same, shot, problems}) => {
  await js("window.page = document.querySelector('#timeline'); window.lines = () => [...page.querySelectorAll('[data-row]')].filter((r) => r.getClientRects().length); document.querySelector('[data-page=timeline]').click()");
  await until("the last 24 hours are shown first", "lines().length > 0 && page.dataset.hours === '24'"); const day = await js("lines().length");
  await shot("timeline");
  await js("{ const s = page.querySelector('select'); s.value = '168'; s.dispatchEvent(new Event('input', {bubbles: true})); }");
  await until("7 days hold more tickets", `lines().length > ${day}`); await shot("timeline-week");
  await same("a bar says what it is, and for how long", "/^Agent at Work: .+ to .+, 23 min$/.test(lines().at(-2).querySelector('i.work span').textContent)", true);
  await same("only the tickets of the range are counted", "page.querySelector('.count').textContent === `${lines().length} of ${lines().length}`", true);
  await same("nothing is wider than the page", "document.documentElement.scrollWidth <= innerWidth", true);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
