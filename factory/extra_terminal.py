"""Open Terminal: in the panel of an agent's conversation, that conversation in your agent program, in the page."""

from pathlib import Path

from factory.board_tab import FULL_CONTEXT, IN_A_TICKET, Extra

LEAVE = "Ctrl+]"
OPENS = "Opens the terminal on its conversation"

STYLE = (Path(__file__).resolve().parent / "web" / "xterm.css").read_text(encoding="utf-8") + """
.terminal-tools { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 8px 18px;
  border-bottom: 1px solid var(--line); }
.terminal-tools [role=status] { flex: 1; min-width: 0; margin: 0; color: var(--dim); font-size: 13px; }
.terminal-tools .leave { color: var(--dim); font-size: 13px; }
.terminal-tools[hidden], .terminal-tools [hidden], .terminal-screen[hidden] { display: none; }
.terminal-screen { flex: 1; min-height: 0; padding: 8px; background: #000; overflow: hidden; }
dialog.drawer.terminal-shown > :is(.page, form.bar) { display: none; }
@media (max-width: 700px) {
  dialog.drawer.terminal-shown > .bar:first-child > :is(button, a):not([data-close]) { display: none; }
  .terminal-screen { padding: 4px; }
}
"""

SCRIPT = """
const LEAVE_KEY = "]";
const terminalNonce = document.currentScript.nonce;
let terminalScripts;

function loadTerminal() {
  terminalScripts ??= (async () => {
    for (const name of ["xterm", "xterm-addon-fit"]) {
      await new Promise((done, failed) => document.head.append(
        make("script", {src: `web/${name}.js`, nonce: terminalNonce, onload: done, onerror: failed})));
    }
  })();
  return terminalScripts;
}

async function terminalAsk(act, key, more = {}) {
  try {
    const reply = await fetch("terminal", {method: "POST", body: JSON.stringify({act, key, ...more})});
    return await reply.json();
  } catch {
    return {error: "The board does not answer."};
  }
}

const handBack = document.body.appendChild(make("dialog", {className: "small", id: "hand-back"}));
handBack.innerHTML = `<div class="bar"><h2></h2></div><div class="page"><p></p><p class="calls">
<button type="button" value="yes">Hand Back</button> <button type="button" value="no">Keep It Mine</button></p></div>`;
handBack.addEventListener("click", (event) => {
  if (event.target.value) handBack.close(event.target.value);
});

function askHandBack(key) {
  const agent = !key.startsWith("RECUR-") && !key.startsWith("SETUP-");
  const [title, text, yes, no] = agent
    ? [`Hand ${key} Back to the Factory?`, "Its terminal is closed either way.", "Hand Back", "Keep It Mine"]
    : ["Let Its Agent Go On?", "It was stopped, or had something to answer.", "Go On", "Leave It"];
  handBack.querySelector("h2").textContent = title;
  handBack.querySelector("p").textContent = text;
  const [first, second] = handBack.querySelectorAll("button");
  first.textContent = yes;
  second.textContent = no;
  handBack.returnValue = "no";
  popUp(handBack);
  return new Promise((done) => handBack.addEventListener("close", () => done(handBack.returnValue === "yes"),
    {once: true}));
}

function terminalPanel(box, keyNow) {
  const tools = make("div", {className: "terminal-tools", hidden: true});
  const opener = make("button", {type: "button", textContent: "Open Terminal"});
  const view = make("button", {type: "button", textContent: "Show Terminal", hidden: true});
  const closer = make("button", {type: "button", textContent: "Close Terminal", hidden: true});
  const leave = make("span", {className: "leave", hidden: true});
  leave.innerHTML = "<kbd>Ctrl+]</kbd> Leaves the Terminal";
  const status = make("p", {role: "status"});
  const screen = make("div", {className: "terminal-screen", hidden: true});
  tools.append(opener, view, closer, leave, status);
  addHot(opener, "O");
  addHot(view, "O");
  box.querySelector(".bar").after(tools, screen);
  let session = null, asked = 0;

  const show = (on) => {
    box.classList.toggle("terminal-shown", on);
    screen.hidden = leave.hidden = !on;
    view.textContent = on ? "Show Conversation" : "Show Terminal";
    if (on && session) {
      resize();
      session.term.focus();
    }
  };

  const buttons = () => {
    opener.hidden = Boolean(session && !session.ended);
    view.hidden = closer.hidden = !session;
  };

  function resize() {
    if (!session || screen.hidden || session.ended) return;
    const fits = session.fit.proposeDimensions();
    if (!fits || fits.cols < 2 || fits.rows < 2) return;
    session.fit.fit();
    const size = `${session.term.cols}x${session.term.rows}`;
    if (size === session.size) return;
    session.size = size;
    terminalAsk("resize", session.key, {cols: session.term.cols, rows: session.term.rows});
  }

  async function send(mine, data) {
    mine.typed += data;
    if (mine.sending) return;
    mine.sending = true;
    while (mine.typed && !mine.ended) {
      const part = mine.typed.slice(0, 4096);
      mine.typed = mine.typed.slice(part.length);
      const said = await terminalAsk("input", mine.key, {data: part});
      if (said.error) status.textContent = said.error;
    }
    mine.sending = false;
  }

  async function follow(mine) {
    let end = null;
    for (let tries = 0; tries < 5 && !end && mine === session; tries++) {
      try {
        const reply = await fetch("terminal", {method: "POST", body: JSON.stringify({act: "read", key: mine.key}),
          signal: mine.stop.signal});
        if (!reply.ok) break;
        const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
        mine.term.reset();
        let left = "";
        for (;;) {
          const {value, done} = await reader.read();
          if (done) break;
          const lines = (left + value).split("\\n");
          left = lines.pop();
          for (const frame of lines.map((line) => JSON.parse(line))) {
            if (frame.data) mine.term.write(Uint8Array.from(atob(frame.data), (c) => c.charCodeAt(0)));
            if (frame.end) end = frame;
            tries = 0;
          }
        }
      } catch {
        if (mine.stop.signal.aborted) return;
      }
      if (!end) await new Promise((done) => setTimeout(done, 1000));
    }
    if (mine !== session) return;
    mine.ended = true;
    status.textContent = end?.end ?? "The connection to the terminal was lost.";
    buttons();
    if (end && !end.taken && end.offer) await leaveIt(true);
  }

  async function open(button) {
    const key = keyNow();
    opener.disabled = true;
    const stop = button.textContent.startsWith(SURE);
    if (!stop) status.textContent = "Opening...";
    else status.textContent = "Stopping its agent, which can take two minutes...";
    const said = await terminalAsk("open", key, {stop});
    opener.disabled = false;
    if (said.running) {
      status.textContent = "Its agent is at work. Stopping it hands the conversation to you.";
      sure(opener, "Stop the Agent");
      return;
    }
    if (said.error) {
      status.textContent = said.error;
      return;
    }
    if (key !== keyNow() || !box.open) {
      terminalAsk("close", key, {handback: said.offer});
      return;
    }
    try {
      await loadTerminal();
    } catch {
      terminalScripts = undefined;
      terminalAsk("close", key, {handback: said.offer});
      status.textContent = "The terminal could not be loaded. Reload the page and try again.";
      return;
    }
    drop();
    status.textContent = said.narrow ? "It has the same limits as its agent's runs." : "";
    screen.hidden = false;
    box.classList.add("terminal-shown");
    const term = new window.Terminal({cursorBlink: false, scrollback: 5000, fontSize: 13,
      fontFamily: "ui-monospace, Menlo, Consolas, monospace"});
    const fit = new window.FitAddon.FitAddon();
    term.loadAddon(fit);
    term.open(screen);
    const mine = {key, term, fit, offer: said.offer, typed: "", stop: new AbortController()};
    session = mine;
    term.onData((data) => send(mine, data));
    term.attachCustomKeyEventHandler((event) => {
      if (event.ctrlKey && event.key === LEAVE_KEY) {
        if (event.type === "keydown") box.focus();
        event.preventDefault();
        return false;
      }
      if (event.ctrlKey && event.shiftKey && event.code === "KeyC" && term.hasSelection()) {
        if (event.type === "keydown") navigator.clipboard.writeText(term.getSelection());
        event.preventDefault();
        return false;
      }
      return true;
    });
    buttons();
    show(true);
    follow(mine);
  }

  function drop() {
    if (!session) return;
    session.stop.abort();
    session.term.dispose();
    session = null;
    screen.replaceChildren();
    show(false);
    buttons();
  }

  async function leaveIt(ended = false) {
    const mine = session;
    if (!mine) return;
    if (!ended) drop();
    const handback = mine.offer && await askHandBack(mine.key);
    if (ended) drop();
    const said = await terminalAsk("close", mine.key, {handback});
    const text = said.error ?? said.said ?? "";
    if (box.open && keyNow() === mine.key) status.textContent = text;
    else if (text) say(document.querySelector("#all"), text, !said.error);
    check();
  }

  async function check() {
    if (!box.open) return;
    const key = keyNow(), turn = ++asked;
    if (session && session.key !== key) {
      status.textContent = "";
      await leaveIt();
      return;
    }
    const said = JSON.parse(await look(`terminal/${key}`) ?? '{"can": false}');
    if (turn !== asked || key !== keyNow()) return;
    tools.hidden = !said.can && !session;
    buttons();
  }

  opener.addEventListener("click", () => open(opener));
  view.addEventListener("click", () => show(screen.hidden));
  closer.addEventListener("click", () => leaveIt());
  screen.addEventListener("keydown", (event) => event.stopPropagation());
  screen.addEventListener("focusin", () => { box.closedBy = "none"; });
  screen.addEventListener("focusout", () => { box.closedBy = "closerequest"; });
  box.addEventListener("cancel", (event) => {
    if (screen.contains(document.activeElement)) event.preventDefault();
  });
  box.addEventListener("close", () => {
    tools.hidden = true;
    status.textContent = "";
    leaveIt();
  });
  new ResizeObserver(resize).observe(screen);
  new MutationObserver(() => {
    status.textContent = "";
    tools.hidden = !session;
    check();
  }).observe(box, {attributeFilter: ["open", "data-key"]});
  setInterval(check, 3000);
}

terminalPanel(context, () => context.dataset.key);
for (const [name, key] of [["#operations", "RECUR-ops"], ["#setup-chat", "SETUP-settings"]]) {
  const box = document.querySelector(name);
  if (box) terminalPanel(box, () => box.dataset.key ?? key);
}
"""

EXTRA = Extra(
    area=FULL_CONTEXT,
    keys={
        IN_A_TICKET: {"O": OPENS, LEAVE: "Leaves the terminal"},
        "environments": {"O": OPENS, LEAVE: "Leaves the terminal"},
        "settings": {"O": OPENS, LEAVE: "Leaves the terminal"},
    },
    style=STYLE,
    script=SCRIPT,
)
