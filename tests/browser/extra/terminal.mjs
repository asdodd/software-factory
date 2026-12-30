// Open Terminal, with the simulator's stand-in for the agent program: typing, leaving, returning, a phone's width
// and handing back.
import {drive, wait} from "../page.mjs";

const SHOWN = "[...document.querySelectorAll('dialog[open] .xterm-rows > div')].map((row) => row.textContent).join('\\n')";
const BUTTON = (name) => `[...document.querySelectorAll('dialog[open] .terminal-tools button')]
  .find((one) => one.textContent === '${name}' && one.getClientRects().length)`;

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "600"],
  async ({send, js, check, until, same, type, press, shot, problems}) => {
  const chord = async (key, code, number, modifiers) => {
    const event = {key, code, modifiers, windowsVirtualKeyCode: number};
    await send("Input.dispatchKeyEvent", {...event, type: "keyDown"});
    await send("Input.dispatchKeyEvent", {...event, type: "keyUp"});
  };
  const said = (what, text) => until(what, `${SHOWN}.includes(${JSON.stringify(text)})`);
  await until("the cards are there", "document.querySelectorAll('article h3').length > 3");
  await js("openContext('SIM-3'); true");
  await until("the panel has an Open Terminal button", `Boolean(${BUTTON("Open Terminal")})`);
  await shot("terminal-button");
  await js(`${BUTTON("Open Terminal")}.click()`);
  await said("the program's output shows", "Stand-in agent");
  await said("it has the panel's size", "The terminal is ");
  await type("hello");
  await press("Enter");
  await said("typing reaches it", "You typed: hello");
  await press("ArrowUp");
  await said("arrows reach it", "[Up]");
  await chord("c", "KeyC", 67, 2);
  await said("Ctrl+C reaches it", "Interrupted.");
  await type("x b ?");
  await press("Escape");
  await wait(300);
  await same("hot keys and Escape leave the panel open", "document.querySelector('#context').open", true);
  await shot("terminal-open");
  await chord("]", "BracketRight", 221, 2);
  await same("Ctrl+] leaves the terminal", "document.activeElement.id", "context");
  await js(`${BUTTON("Show Conversation")}.click()`);
  await until("the conversation is back", "document.querySelector('#context .page').offsetParent !== null");
  await js(`${BUTTON("Show Terminal")}.click()`);
  await said("and the terminal is as it was", "You typed: hello");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 780, deviceScaleFactor: 1, mobile: false});
  await wait(1500);
  await until("it fits a phone", "document.querySelector('#context .xterm-screen').getBoundingClientRect().width <= 390"
    + " && document.documentElement.scrollWidth <= 390");
  await shot("terminal-phone");
  await send("Emulation.clearDeviceMetricsOverride");
  await js("document.querySelector('#context').close(); true");
  await until("leaving offers to hand it back",
    "document.querySelector('#hand-back').open && document.querySelector('#hand-back h2').textContent.includes('SIM-3')");
  await shot("terminal-hand-back");
  await js("document.querySelector('#hand-back [value=yes]').click(); true");
  await until("and hands it back", "document.querySelector('#all [role=status]').textContent.includes('Handed SIM-3')");
  await js("openContext('SIM-3'); true");
  await until("the button is there again", `Boolean(${BUTTON("Open Terminal")})`);
  await js(`${BUTTON("Open Terminal")}.click()`);
  await said("it opens again", "Stand-in agent");
  await type("exit");
  await press("Enter");
  await until("the program's end is said, with the offer", "document.querySelector('#hand-back').open");
  await js("document.querySelector('#hand-back [value=no]').click(); true");
  await until("a kept ticket stays", "document.querySelector('#context [role=status]').textContent !== null"
    + " && !document.querySelector('#context .terminal-screen .xterm')");
  await js("document.querySelector('#context').close(); location.hash = 'environments'; true");
  await until("Check Operations is there", "Boolean(document.querySelector('#operations'))");
  await js("popUp(document.querySelector('#operations')); true");
  await until("its panel has the button", `Boolean(${BUTTON("Open Terminal")})`);
  await js(`${BUTTON("Open Terminal")}.click()`);
  await said("and opens its conversation", "conversation sim-ops");
  await shot("terminal-operations");
  await js("document.querySelector('#operations').close(); true");
  await until("closing it asks nothing when nothing waited", "!document.querySelector('#operations').open");
  await js("document.querySelector('#hand-back').close(); location.hash = 'settings'; true");
  await until("Settings has its button for the agent", "Boolean(document.querySelector('[data-ask-agent=settings]'))");
  await js("document.querySelector('[data-ask-agent=settings]').click(); true");
  await until("Set Up With Agent has the button once it answered", `Boolean(${BUTTON("Open Terminal")})`, 600);
  await js(`${BUTTON("Open Terminal")}.click()`);
  await said("and opens its conversation", "conversation sim-settings");
  await shot("terminal-setup");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {longest: 120});
