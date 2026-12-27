// A new board points to Getting Started, below whatever needs fixing.
import {drive} from "../page.mjs";

await drive(() => ["factory.board", "--config", new URL("../../../factory/factory.example.toml", import.meta.url).pathname, "--serve", "0", "--no-open"], async ({js, until, press, shot}) => {
  await until("a new board says where to start", "document.querySelector('.welcome')?.getClientRects().length"); await shot("welcome");
  await until("without hiding what needs fixing", "document.querySelector('#warning').open"); await press("x");
  await js("document.querySelector('.welcome button').click()");
  await until("it opens the guide and is gone", "location.hash === '#start' && !document.querySelector('#start').hidden && !document.querySelector('.welcome')");
  await until("with what to do first", "document.querySelectorAll('#start .steps .no').length === 3"); await shot("start-new");
});
