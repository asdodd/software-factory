// See What Needs You: it goes through what needs a person, and keeps a reply that isn't sent.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "9"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.box = document.querySelector('#context'); window.start = document.querySelector('header .next'); window.more = box.querySelector('.next'); true");
  await until("the dashboard has it", "!start.hidden");
  await shot("next");
  await press("n"); await until("N opens the first", "box.open && box.dataset.key && !more.hidden");
  await until("a question comes first", "box.querySelector('.page').textContent.includes('Needs your answer')");
  const first = await js("box.dataset.key");
  await js("box.querySelector('textarea').value = 'half a reply'"); await press("n");
  await same("a reply that isn't sent stays", "box.dataset.key + box.querySelector('textarea').value", `${first}half a reply`);
  await js("box.querySelector('textarea').value = ''"); await press("n"); await wait(500);
  check("N goes to another", await js("box.open && box.dataset.key") !== first);
  await until("and shows it", "box.querySelector('.page').textContent.length > 40"); await shot("next-open");
  await js("box.close(); document.querySelector('[data-page=models]').click()");
  await until("other pages don't have it", "start.hidden");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
