// Set Up With Agent in the simulator: a conversation on the right, old beside new, and one button that saves.
import {drive, wait} from "./page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "1"],
  async ({js, check, until, type, press, send, shot}) => {
    const turns = "#setup-chat .turn[data-who=agent]";
    const say = async (text) => {
      await js(`document.querySelector("#setup-chat textarea").focus()`);
      await type(text);
      await press("Enter");
    };
    await js(`box = document.querySelector("#warning"); box.showModal = () => {}; location.hash = "settings"`);
    await until("the button is there", `Boolean(document.querySelector("#settings .set-up")?.offsetParent)`);
    await wait(500);
    await shot("settings");
    await js(`document.querySelector("#settings .set-up").click()`);
    await until("a conversation opens", `document.querySelector("#setup-chat").open`);
    await until("the agent asks", `document.querySelectorAll("${turns}").length === 1`);
    await until("old and new sit side by side", `/Now\\s*3\\s*New\\s*4/.test(document.querySelector(
      "#setup-chat .proposal")?.innerText)`);
    await say("2");
    await until("an answer is proposed", `document.querySelectorAll("#setup-chat .proposal").length === 2`);
    await shot("proposed");
    await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 2, mobile: true});
    await wait(500);
    check("nothing is cut off at a phone's width", await js(`(() => {
      const page = document.querySelector("#setup-chat .page"); return page.scrollWidth <= page.clientWidth; })()`));
    await shot("proposed-phone");
    await say("change the launcher " + "long ".repeat(200));
    await until("the launcher is refused", `document.querySelector("#setup-chat").innerText.includes(
      "launcher.start can't be changed here")`);
    await shot("refused-phone");
    await js(`document.querySelector("#setup-chat .keep").click()`);
    await until("saving clears the proposals", `!document.querySelector("#setup-chat .proposal")
      && document.querySelector("#setup-chat").innerText.includes("Saved.")`);
    await shot("saved-phone");
    await js(`document.querySelector("#setup-chat [data-close]").click()`);
    await until("the page shows the saved value",
      `document.querySelector('#settings [name="supervisor.max_agents"]').value === "4"`);
    await wait(800);
    await shot("after-phone");
  });
