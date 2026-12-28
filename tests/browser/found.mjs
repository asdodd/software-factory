// The Settings page with found settings: where each came from, and Use writing a suggested one to factory.toml.
import {mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {drive, wait} from "./page.mjs";

const HOST = "https://gitlab.invalid";
let dir;

function board(folder) {
  dir = folder;
  mkdirSync(`${dir}/state`);
  writeFileSync(`${dir}/factory.toml`, `[supervisor]\nstate_dir = "${dir}/state"\n[code]\nkind = "gitlab"\nurl = "${HOST}"
[code.projects]\nportal = "web/portal"\n`);
  const one = (value, source, more = {}) => ({value, source, at: 1798000000, tool: `gitlab ${HOST}`, failed: "", ...more});
  const long = "a-very-long-username-that-somebody-really-has-in-their-code-tool-0123456789";
  writeFileSync(`${dir}/state/found.json`, JSON.stringify({bots: {covbot: "GitLab"}, found: {
    "scope.user": one(long, "your GitLab account"),
    "supervisor.max_agents": one(2, "this computer's cores and memory, which others on it share"),
    "code.projects": one({extra: "web/extra"}, "the clones in repos/"),
    "code.branch_only": one(["portal"], "GitLab, which lets you open no MRs there", {failed: "GitLab didn't answer"}),
  }}));
  return ["factory.board", "--config", `${dir}/factory.toml`, "--serve", "0", "--at", "settings"];
}

const LINES = `[...document.querySelectorAll("#settings .looked")].map((p) => p.firstChild.textContent).join("|")`;
const click = (name) => `document.querySelector('#settings [data-name="${name}"] .use').click()`;

await drive(board, async ({js, check, until, shot, send, problems}) => {
  await until("a suggestion says where it came from", `${LINES}.includes("from your GitLab account.")`);
  const lines = await js(LINES);
  for (const said of ["add extra=web/extra, from the clones in repos/", "GitLab didn't answer", "Also skipped: covbot"]) {
    check(`it says ${said}`, lines.includes(said), lines);
  }
  await js(`document.querySelectorAll('#settings .head[aria-expanded=false]').forEach((head) => head.click())`);
  const fits = `document.documentElement.scrollWidth <= innerWidth`;
  check("nothing is wider than the page", await js(fits));
  await shot("found-wide");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 1600, deviceScaleFactor: 1, mobile: true});
  await wait(500);
  check("nothing is wider than a phone", await js(fits));
  await js(`document.querySelector('#settings [data-name="scope.user"]').scrollIntoView()`);
  await shot("found-phone");
  await send("Emulation.clearDeviceMetricsOverride");
  const file = () => readFileSync(`${dir}/factory.toml`, "utf8");
  for (const [name, wanted] of [["scope.user", "user = \"a-very-long"], ["supervisor.max_agents", "max_agents = 2"],
    ["scope.repos", "extra = \"web/extra\""]]) {
    await js(click(name));
    for (let i = 0; i < 100 && !file().includes(wanted); i++) await wait(100);
    check(`Use writes ${name}`, file().includes(wanted), file());
    await until(`the suggestion for ${name} goes`, `!document.querySelector('#settings [data-name="${name}"] .use')`);
  }
  await shot("found-used");
  check("no errors on the page", !problems.length, problems.join("; "));
});
