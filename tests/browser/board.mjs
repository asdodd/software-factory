// The dashboard: its columns, cards, buttons and messages, wide and narrow.
import {drive, wait} from "./page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4"], async ({js, check, until, send, type, press, shot, problems, board}) => {
  await js(`window.kinds = new Set(); new MutationObserver(() => document.querySelectorAll("article").forEach((a) => kinds.add(a.dataset.kind)))
    .observe(document.querySelector("main"), {subtree: true, childList: true, attributes: true}); true`);
  await until("twenty-six cards appear", "document.querySelectorAll('article').length === 26");
  await js("document.querySelector('[data-page=ready]').click()");
  const next = () => js("[...document.querySelectorAll('#ready tbody tr')].map((r) => r.children[1].textContent).join()");
  await until("five tickets are up next", "document.querySelectorAll('#ready tbody tr').length === 5");
  check("up next is sorted by priority", await next() === "SIM-1,SIM-18,SIM-20,SIM-5,SIM-12", await next());
  await until("one place is left, shown on Up Next only", "document.querySelector('#ready .held').textContent === '19 of 20 claimed' && !document.querySelector('header').textContent.includes('claimed')");
  check("the dropdown is gone", await js("!document.querySelector('#claim') && !document.querySelector('header select')"));
  const place = await js("[document.querySelector('header').offsetHeight, innerWidth, document.documentElement.scrollWidth].join()");
  await js("document.querySelector('[data-claim=SIM-1]').click()");
  await until("Claim claims it", "document.querySelector('#ready [role=status]').textContent.startsWith('Claimed SIM-1') && document.querySelectorAll('#ready tbody tr').length === 4");
  await until("the factory is full, says so in color, and every Claim is off", "(() => { const h = document.querySelector('#ready .held'); return h.textContent === '20 of 20 claimed, so finish one first' && [...document.querySelectorAll('[data-claim]')].every((b) => b.disabled) && getComputedStyle(h).color !== getComputedStyle(document.querySelector('#updated')).color; })()");
  check("the bar still fits", await js("document.documentElement.scrollWidth <= innerWidth"), place);
  await until("the claimed message goes away", "document.querySelector('#ready [role=status]').textContent === ''");
  await js("document.querySelector('[data-page=board]').click()");
  await until("twenty-seven cards appear", "document.querySelectorAll('article').length === 27");
  const left = () => js("[...document.querySelectorAll('#limits meter')].map((m) => m.value).join()");
  const before = await left();
  check("the heading, and every important word of every button, is capitalized", await js(`(() => { const names = [...document.querySelectorAll("form button")].map((b) => b.textContent);
    return document.querySelector("h1").textContent === "Software Factory" && document.title === "Software Factory" && names.length > 30
      && names.every((n) => n.split(" ").every((w) => ["to", "the"].includes(w) || /^[A-Z]/.test(w))); })()`));
  check("each bar has its model's name from the settings, and its ID", await js(`[...document.querySelectorAll("#limits label")].map((l) => l.title + "=" + l.firstChild.data.trim()).join()
    === "claude-opus-5-5=Opus 5.5,claude-sonnet-5-5=Sonnet 5.5,gpt-luna=GPT Luna"`));
  check("three limit bars with readable numbers", await js("[...document.querySelectorAll('#limits label')].length === 3 && [...document.querySelectorAll('#limits label')].every((l) => / of (300|150) requests left$/.test(l.textContent) && l.querySelector('meter').offsetWidth > 50)"), before);
  await js(`window.find = (k) => [...document.querySelectorAll("article")].find((a) => a.querySelector("h3 button").textContent.match(/^[\\w-]+/)[0] === k);
    window.col = (k) => find(k)?.closest("section").querySelector("h2").textContent.replace(/ \\(.*/, "");
    window.click = (k, name) => [...find(k).querySelectorAll("form button")].find((b) => b.textContent === name).click();
    window.said = (k) => find(k).querySelector("[role=status]").textContent; window.marked = document.querySelector("main"); true`);
  check("collapsed cards stay short", await js("Math.max(...[...document.querySelectorAll('article')].map((a) => a.offsetHeight)) <= 130"), String(await js("Math.max(...[...document.querySelectorAll('article')].map((a) => a.offsetHeight))")));
  check("collapsed cards hide details and boxes", await js("[...document.querySelectorAll('article form, article .more')].every((e) => !e.offsetHeight)"));
  await shot("collapsed");
  await until("four kinds of help, each with its own color and label", `(() => { const kinds = {"SIM-2": "Needs your answer",
    "SIM-4": "Ready to merge", "SIM-13": "Something's stuck", "SIM-14": "For you to wrap up"};
    const seen = Object.entries(kinds).map(([k, label]) => { const tag = find(k).querySelector(".tag");
      return tag?.textContent === label && getComputedStyle(find(k)).borderLeftColor === getComputedStyle(tag).color && getComputedStyle(tag).color; });
    return seen.every(Boolean) && new Set(seen).size === 4; })()`);
  for (const scheme of ["light", "dark"]) {
    await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme}]});
    const worst = await js(`(() => { const lum = (c) => { const v = c.match(/[\\d.]+/g).slice(0, 3).map((x) => x / 255).map((x) => x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
      return Math.min(...[...document.querySelectorAll(".tag, .legend span")].map((t) => { const [a, b] = [getComputedStyle(t).color, getComputedStyle(t.closest("article") ?? document.body).backgroundColor].map(lum).sort((x, y) => y - x); return (a + .05) / (b + .05); })); })()`);
    check(`labels are readable in ${scheme} mode (${worst.toFixed(1)} to 1)`, worst >= 4.5);
  }
  check("each column has a key, with a different color for each entry", await js(`[...document.querySelectorAll("section")].every((s) => {
    const colors = [...s.querySelectorAll(".legend span")].map((e) => getComputedStyle(e, "::before").backgroundColor);
    return colors.length > 1 && new Set(colors).size === colors.length; })`));
  check("every card has a color from its own column's key", await js(`[...document.querySelectorAll("article")].every((a) =>
    [...a.closest("section").querySelectorAll(".legend span")].some((e) => e.dataset.kind === a.dataset.kind))`));
  check("the status is in the details, between the ticket and the driver, and not in the heading", await js(`(() => { const c = find("SIM-4");
    const names = [...c.querySelectorAll("dt")].map((e) => e.textContent), i = names.indexOf("Status");
    return names[i - 1] === "Priority" && names[i - 2] === "Ticket" && names[i + 1] === "Driver" && c.querySelectorAll("dd")[i].textContent === "In Review" && !c.querySelector("h3").textContent.includes("In Review"); })()`));
  await js(`window.look = () => { const s = getComputedStyle(find("SIM-2")); return [s.borderLeftColor, s.borderTopColor, s.backgroundColor, s.color].join(); };
    window.before = look(); true`);
  await js("find('SIM-2').querySelector('.body').click()");
  check("selecting keeps the card's colors and adds a ring", await js("look() === before && getComputedStyle(find('SIM-2')).outlineStyle === 'solid'"), await js("look() + ' was ' + before"));
  check("a click does not focus the box", await js("document.activeElement !== find('SIM-2').querySelector('input')"));
  await press("m");
  check("M opens the box, focused", await js("document.activeElement === find('SIM-2').querySelector('input') && find('SIM-2').querySelector('.more').offsetHeight > 0"));
  await until("links to the ticket and its MR", "find('SIM-4').querySelectorAll('a').length === 2");
  await shot("open");
  await type("approved, go ah");
  await js("window.kept = find('SIM-2'); true");
  await js("fetch('', {method: 'POST', body: new URLSearchParams({key: 'SIM-2', line: 'from elsewhere'})}).then(() => true)");
  await until("the card moves while it is being typed in", "['Working', 'Not running'].includes(col('SIM-2'))");
  check("typed text, cursor and focus survive the move", await js("find('SIM-2') === kept && document.activeElement === kept.querySelector('input') && document.activeElement.value === 'approved, go ah' && document.activeElement.selectionStart === 15"));
  await type("ead"); await press("Enter");
  await until("Enter sends it and clears the box", "said('SIM-2').startsWith('Sent to SIM-2') && find('SIM-2').querySelector('input').value === ''");
  await js("find('SIM-3').querySelector('h3 button').click()");
  check("opening another closes the first", await js("document.querySelectorAll('article.open').length === 1 && find('SIM-3').classList.contains('open')"));
  const layout = `(() => { const card = document.querySelector("article.open"), box = (e) => e.getBoundingClientRect();
    const input = card.querySelector("input"), halt = card.querySelector("[value=halt], [value=resume]"), calls = [...card.querySelectorAll(".calls button")];
    const wide = calls.length % 2 ? calls.slice(1) : calls, bad = [];
    input.focus();
    const ring = getComputedStyle(input).outlineColor, edge = getComputedStyle(card).borderLeftColor;
    if ([...card.querySelectorAll("form button")].some((b) => b.textContent === "Send")) bad.push("Send is still there");
    if (halt && (calls.at(-1) !== halt || box(halt).left <= box(calls[0]).left)) bad.push("Halt is not at the bottom right");
    if (new Set(wide.map((b) => Math.round(box(b).width))).size > 1) bad.push("uneven widths");
    if (Math.abs(box(calls.at(-1)).right - box(input).right) > 1 || Math.abs(box(calls[0]).left - box(input).left) > 1) bad.push("edges do not line up");
    if (calls.some((b) => b.scrollWidth > b.clientWidth)) bad.push("cut-off words");
    const shut = {"clean-up": "This ticket is closed", broke: "Its files can't be read"}[card.dataset.kind] ?? (card.querySelector("[value=takeback]") ? "" : "Say it in your conversation");
    if (input.disabled !== Boolean(shut) || shut && input.placeholder !== shut) bad.push("the box is " + (input.disabled ? "off" : "on") + ", saying " + input.placeholder);
    if (!input.disabled && ring !== edge) bad.push("ring " + ring + ", card " + edge);
    return bad.join("; ") + "|" + card.dataset.kind + ", " + calls.length + " buttons in " + new Set(calls.map((b) => box(b).top)).size + " rows, card " + Math.round(box(card).width) + " wide, heights " + [...new Set(calls.map((b) => Math.round(box(b).height)))]; })()`;
  for (const kind of await js("[...new Set([...document.querySelectorAll('article')].map((a) => a.dataset.kind))]")) {
    await js(`(() => { const a = document.querySelector('article[data-kind="${kind}"]'); if (a && !a.classList.contains("open")) a.querySelector("h3 button").click(); })()`);
    const [bad, about] = (await js(layout)).split("|");
    check("tidy buttons, in the card's own color: " + about, !bad, bad);
  }
  await js("find('SIM-3').classList.contains('open') || find('SIM-3').querySelector('h3 button').click()");
  await js("click('SIM-3', 'Halt')");
  await until("halting one ticket", "find('SIM-3').dataset.kind === 'halted' && said('SIM-3').startsWith('Halted SIM-3')");
  await js("click('SIM-3', 'Resume')");
  await until("resuming it puts it back", "col('SIM-3') === 'Needs you'");
  await js("click('SIM-3', 'Take Back')");
  await until("taking it back offers the handover", "[...find('SIM-3').querySelectorAll('form button')].some((b) => b.textContent === 'Hand to the Factory')");
  await js("(() => { const real = window.fetch; window.posts = 0; window.fetch = (...a) => { if (a[1]?.method === 'POST') posts++; return real(...a); }; })()");
  await until("then nothing can be typed in it, and it says why", "find('SIM-3').querySelector('input').disabled && find('SIM-3').querySelector('input').placeholder === 'Say it in your conversation'");
  await type("ignored"); check("typing does nothing", await js("find('SIM-3').querySelector('input').value === ''"));
  await js("(() => { const i = find('SIM-3').querySelector('input'); i.disabled = false; i.value = 'hello'; i.form.requestSubmit(); i.form.requestSubmit(); })()");
  await until("a refused message says why and stays in the box", "said('SIM-3').includes('a person is driving') && find('SIM-3').querySelector('input').value === 'hello'");
  check("sending again right away does not send it twice", await js("posts === 1"), String(await js("posts")));
  await press("Escape");
  check("Escape closes it", await js("!document.querySelector('article.open')"));
  const red = `(b) => getComputedStyle(b).backgroundColor === "rgb(180, 35, 24)" && getComputedStyle(b).color === "rgb(255, 255, 255)"`;
  check("every Halt button is red, and no other button is", await js(`(() => { const all = [...document.querySelectorAll("button")], halts = all.filter((b) => /^Halt/.test(b.textContent));
    return halts.length > 10 && all.every((b) => (${red})(b) === halts.includes(b)); })()`));
  await js("document.querySelector('#all button').click(); document.querySelector('#all button').click()");
  await until("Resume All Tickets is not red", `(() => { const b = document.querySelector("#all button"); return b.textContent === "Resume All Tickets" && !(${red})(b); })()`);
  await until("halting everything keeps all twenty-seven, in the halted column", "document.querySelectorAll('[data-kind=halted]').length >= 25 && document.querySelectorAll('article').length === 27 && [...document.querySelectorAll('article:not([data-kind=clean-up])')].every((a) => a.closest('section').querySelector('h2').textContent.startsWith('Not running'))");
  await shot("halted");
  await js("document.querySelector('#all button').click(); document.querySelector('#all button').click()");
  await until("resuming brings them all back", "document.querySelectorAll('article').length === 27 && col('SIM-3') === 'Needs you' && ['Working', 'Not running'].includes(col('SIM-1'))");
  await until("the answer to resuming arrives", "document.querySelector('#all [role=status]').textContent.startsWith('Resumed')");
  const wasSaid = await js("[said('SIM-3'), document.querySelector('#all [role=status]').textContent].join('|')");
  await until("the limit bars moved", `[...document.querySelectorAll('#limits meter')].map((m) => m.value).join() !== "${before}"`);
  const churn = await js(`new Promise((done) => { let swaps = 0, passes = 0; const body = new MutationObserver((l) => { swaps += l.length; });
    body.observe(document.querySelector("main"), {childList: true, subtree: true, characterData: true});
    new MutationObserver(() => { passes++; }).observe(document.querySelector("#updated"), {childList: true, characterData: true, subtree: true});
    const nodes = [...document.querySelectorAll("article")]; setTimeout(() => done({swaps, passes, same: nodes.every((n) => n.isConnected), main: marked.isConnected}), 9000); })`);
  check("updates happen without replacing the page or any card", churn.passes >= 3 && churn.same && churn.main, JSON.stringify(churn));
  check("a refusal and a reported problem stay", /a person is driving.*\|.* But: /.test(wasSaid) && wasSaid === await js("[said('SIM-3'), document.querySelector('#all [role=status]').textContent].join('|')"), wasSaid);
  console.log("     in 9 seconds:", JSON.stringify(churn));
  await until("CI is seen both queued and running, and agents both building and reviewing", "['ci-queue', 'ci-running', 'building', 'reviewing'].every((k) => kinds.has(k))");
  await send("Emulation.setDeviceMetricsOverride", {width: 420, height: 800, deviceScaleFactor: 1, mobile: false});
  await js("find('SIM-4').querySelector('.body').click()");
  check("an open card's box, buttons and links fit inside it when narrow", await js("[...find('SIM-4').querySelectorAll('input, button, a')].every((e) => e.getBoundingClientRect().right <= find('SIM-4').getBoundingClientRect().right)"));
  check("no sideways scrolling when narrow", await js("document.documentElement.scrollWidth <= 420"), await js("[...document.querySelectorAll('body *')].filter((e) => e.getBoundingClientRect().right > 420).map((e) => e.tagName + '.' + e.className + '#' + e.id + ' ' + Math.round(e.getBoundingClientRect().right)).slice(0, 12).join('; ')"));
  const running = [...problems];
  board.kill("SIGINT");
  await until("it says so when the board stops", "document.querySelector('#updated').textContent.startsWith('The board has stopped')");
  const real = running.filter((p) => !/ERR_CONNECTION_REFUSED|400 \(Bad Request\)|ERR_EMPTY|favicon|404/.test(p));
  check("no script errors or blocked content", real.length === 0, real.join("\n"));
});
