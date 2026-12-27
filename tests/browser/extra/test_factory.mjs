// Test Factory: a factory with labels of its own says so beside the title.
import {mkdirSync, writeFileSync} from "node:fs";
import {drive} from "../page.mjs";

let dir;
const settings = (labels) => writeFileSync(`${dir}/factory.toml`, `[supervisor]\nstate_dir = "${dir}/state"\n[scope]\nuser = "me"\nprojects = ["A"]\nrepos = ["portal"]\n[tickets]\nkind = "file"\npath = "${dir}/tracker.json"\n${labels}\n[launcher]\nstart = ["true"]\nstop = ["true"]\n`);

await drive((folder) => {
  dir = folder;
  mkdirSync(`${dir}/state`);
  writeFileSync(`${dir}/tracker.json`, JSON.stringify({tickets: {}}));
  settings('labels = "ai-test"');
  return ["factory.board", "--config", `${dir}/factory.toml`, "--serve", "0", "--no-open"];
}, async ({js, check, until, problems}) => {
  await until("a test factory names its labels", "document.querySelector('header .test-factory')?.textContent === 'Test Factory: ai-test'");
  check("nothing went wrong on the page", problems.length === 0, problems.join("; "));
});
