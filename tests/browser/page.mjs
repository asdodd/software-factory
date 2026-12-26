// What the page checks share: the board in a headless Chrome, both with a throwaway home folder.
import {spawn} from "node:child_process";
import {existsSync, mkdtempSync, rmSync, writeFileSync} from "node:fs";
import {availableParallelism, loadavg, tmpdir} from "node:os";
import {fileURLToPath} from "node:url";

const KIT = fileURLToPath(new URL("../..", import.meta.url));
const CHROMES = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"];
const CODES = {Enter: 13, Escape: 27, ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40};
export const wait = (ms) => new Promise((done) => setTimeout(done, ms));
// software-factory-255: how many times longer a time limit has to be while more wants to run than there are processors.
const slowed = () => Math.max(1, loadavg()[0] / availableParallelism());

function first(program, stream, wanted) {
  return new Promise((found, lost) => {
    let text = "";
    stream.on("data", (more) => {
      text += more;
      const match = text.match(wanted);
      if (match) found(match[0]);
    });
    program.on("error", lost);
    program.on("exit", () => lost(new Error(`it stopped before it was ready: ${text.slice(-500)}`)));
  });
}

async function connect(address, tries) {
  const target = (await (await fetch(`http://${new URL(address).host}/json`)).json()).find((one) => one.type === "page");
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((open) => { socket.onopen = open; });
  const waiting = new Map(), problems = [];
  let id = 0, failed = 0;
  socket.onmessage = ({data}) => {
    const {id: reply, method, params, result} = JSON.parse(data);
    if (reply) waiting.get(reply)(result);
    else if (method === "Runtime.exceptionThrown") problems.push(params.exceptionDetails.exception?.description);
    else if (method === "Log.entryAdded") problems.push(params.entry.text);
  };
  const send = (method, params = {}) => new Promise((done) => {
    waiting.set(++id, done);
    socket.send(JSON.stringify({id, method, params}));
  });
  const js = async (expression) => {
    const {exceptionDetails, result} = await send("Runtime.evaluate",
      {expression, awaitPromise: true, returnByValue: true});
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description);
    return result.value;
  };
  const check = (what, ok, more = "") => {
    if (!ok) failed++;
    console.log(ok ? "ok  " : "BAD ", what, ok ? "" : more);
  };
  const until = async (what, expression, times = tries) => {
    for (let i = 0; i < times * slowed(); i++) {
      if (await js(expression)) return check(what, true);
      await wait(100);
    }
    check(what, false, await js("document.body.innerText.slice(0, 900)"));
  };
  const same = async (what, expression, wanted) => {
    const got = await js(expression);
    check(what, got === wanted, `${got}, not ${wanted}`);
  };
  const type = (text) => send("Input.insertText", {text});
  const press = async (key, modifiers = 0) => {
    const event = {key, modifiers, code: /^[a-z]$/i.test(key) ? `Key${key.toUpperCase()}` : key,
      windowsVirtualKeyCode: CODES[key] ?? key.toUpperCase().charCodeAt(0)};
    await send("Input.dispatchKeyEvent", {...event, type: "keyDown", text: key === "Enter" ? "\r" : undefined});
    await send("Input.dispatchKeyEvent", {...event, type: "keyUp"});
  };
  const shot = async (name) => {
    if (!process.env.SHOTS) return;
    const {data} = await send("Page.captureScreenshot");
    writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from(data, "base64"));
  };
  return {send, js, check, until, same, type, press, shot, problems, failures: () => failed};
}

// Starts `python3 -B -m <command(folder)>` and Chrome, opens the board, and runs the steps.
export async function drive(command, steps, {script = "", tries = 250, longest = 90} = {}) {
  const chromeProgram = CHROMES.find((path) => path && existsSync(path));
  if (!chromeProgram) throw new Error("Chrome isn't installed. Set CHROME to its program.");
  const dir = mkdtempSync(`${tmpdir()}/board-`), profile = mkdtempSync(`${tmpdir()}/chrome-`);
  const board = spawn("python3", ["-B", "-m", ...command(dir)],
    {cwd: dir, env: {...process.env, HOME: dir, PYTHONPATH: KIT, FACTORY_RUN: ""}});
  const chrome = spawn(chromeProgram, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
    "--no-first-run", "--window-size=1400,900", "about:blank"]);
  let failed = 1, late;
  const limit = Math.round(longest * slowed());
  const over = new Promise((_, stop) => {
    late = setTimeout(() => stop(new Error(`it took over ${limit} seconds, and was stopped`)), limit * 1000);
  });
  try {
    const [link, address] = await Promise.race([over, Promise.all([first(board, board.stdout, /http:\S+/),
      first(chrome, chrome.stderr, /ws:\S+/)])]);
    const page = await connect(address, tries);
    for (const part of ["Runtime", "Log", "Page"]) await page.send(`${part}.enable`);
    if (script) await page.send("Page.addScriptToEvaluateOnNewDocument", {source: script});
    await page.send("Page.navigate", {url: link});
    await wait(1500);
    await Promise.race([over, steps({...page, board})]);
    failed = page.failures();
  } catch (e) {
    console.log("BAD ", e.stack);
  } finally {
    clearTimeout(late);
    board.kill("SIGINT");
    chrome.kill();
    await wait(1500);
    for (const folder of [dir, profile]) rmSync(folder, {recursive: true, force: true, maxRetries: 5, retryDelay: 300});
  }
  console.log(failed ? `${failed} failed` : "all passed");
  process.exit(failed ? 1 : 0);
}
