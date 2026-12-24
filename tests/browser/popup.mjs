// The popup about issues: none at the start when all is well (sim), one that stays with no setup (board).
import {drive, wait} from "./page.mjs";

const SIM = process.argv[2] === "sim";
const COMMAND = SIM ? ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0"]
  : ["factory.board", "--config", new URL("../../factory/factory.example.toml", import.meta.url).pathname,
    "--serve", "0", "--no-open"];
const WATCH = `window.seen = []; setInterval(() => {
  const box = document.querySelector("#warning");
  if (box && seen.at(-1) !== box.open) seen.push(box.open);
}, 20);`;

await drive(() => COMMAND, async ({js, check}) => {
  await wait(18500);
  const seen = await js("seen"), opened = seen.indexOf(true);
  check(SIM ? "no false alarm at the start" : "the example setup pops up", SIM ? opened < 0 : opened >= 0, seen.join());
  check("once open it stays open", opened < 0 || seen.slice(opened).every(Boolean), seen.join());
}, {script: WATCH});
