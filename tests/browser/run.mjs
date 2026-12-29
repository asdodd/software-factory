// Runs the page checks and prints only what failed. The dashboard's goes first, by itself: it waits for short moments
// of the simulator. The others go a few at a time: node tests/browser/run.mjs [name]...
import {spawn} from "node:child_process";
import {readdirSync} from "node:fs";
import {availableParallelism, loadavg} from "node:os";
import {fileURLToPath} from "node:url";

const ALL = ["board", "pages pages", "keys", "pages jira", "pages agents", "popup sim", "popup board", "claims",
  "models", "table", "finished", "recurring", "found", "setup", "unread", ...readdirSync(new URL("extra/", import.meta.url)).map((file) => `extra/${file.replace(".mjs", "")}`)];
const AT_ONCE = 5, AT_ONCE_BUSY = 2;
const names = process.argv.slice(2);
const todo = ALL.filter((check) => !names.length || names.includes(check) || names.includes(check.split(" ")[0])
  || names.includes(check.replace("extra/", "")));
if (!todo.length) throw new Error(`There is no such check. There are: ${ALL.join(", ")}`);
let failed = 0;

function run(check) {
  const [file, ...args] = check.split(" ");
  const program = spawn(process.execPath, [fileURLToPath(new URL(`${file}.mjs`, import.meta.url)), ...args]);
  let said = "";
  for (const stream of [program.stdout, program.stderr]) stream.on("data", (more) => { said += more; });
  return new Promise((done) => program.on("exit", (code) => {
    if (code !== 0) failed++;
    console.log(code === 0 ? `passed  ${check}` : `FAILED  ${check}\n${said.replace(/^ok .*\n/gm, "")}`);
    done();
  }));
}

const room = () => loadavg()[0] > availableParallelism() ? AT_ONCE_BUSY : AT_ONCE;

async function work() {
  const going = new Set();
  while (todo.length || going.size) {
    while (todo.length && going.size < room()) {
      const one = run(todo.shift()).then(() => going.delete(one));
      going.add(one);
    }
    await Promise.race(going);
  }
}

if (todo[0] === "board") await run(todo.shift());
await work();
process.exit(failed ? 1 : 0);
