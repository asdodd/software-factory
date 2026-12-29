// Markdown and Mermaid in the panels: what is drawn, what untrusted text can't do, and how a growing text behaves.
import {drive, wait} from "../page.mjs";

const script = "window.copied = []; Object.defineProperty(navigator, 'clipboard', {value: {writeText: async (text) => { window.copied.push(text); }}});";
const fence = (kind, lines) => ["```" + kind, ...lines, "```"].join("\n");

const KINDS = {
  flowchart: ["flowchart LR", "A[Start] --> B{Ok?}", "B -->|yes| C[Done]"],
  sequence: ["sequenceDiagram", "Alice->>Bob: Hello", "Bob-->>Alice: Hi"],
  class: ["classDiagram", "Animal <|-- Duck", "Animal : +int age"],
  state: ["stateDiagram-v2", "[*] --> Still", "Still --> Moving"],
  er: ["erDiagram", "CUSTOMER ||--o{ ORDER : places"],
  journey: ["journey", "title My day", "section Work", "Code: 5: Me"],
  gantt: ["gantt", "title Plan", "dateFormat YYYY-MM-DD", "section A", "Task :a1, 2026-01-01, 30d"],
  pie: ["pie title Pets", "\"Dogs\" : 3", "\"Cats\" : 2"],
  quadrant: ["quadrantChart", "x-axis Low --> High", "y-axis Low --> High", "A: [0.3, 0.6]"],
  requirement: ["requirementDiagram", "requirement r1 {", "id: 1", "text: fast", "risk: low", "verifymethod: test", "}"],
  git: ["gitGraph", "commit", "branch dev", "commit", "checkout main", "merge dev"],
  c4: ["C4Context", "Person(a, \"User\")", "System(b, \"Board\")", "Rel(a, b, \"Uses\")"],
  mindmap: ["mindmap", "  root((mind))", "    one", "    two"],
  timeline: ["timeline", "title History", "2025 : Start", "2026 : More"],
  sankey: ["sankey-beta", "A,B,10", "B,C,5"],
  xychart: ["xychart-beta", "x-axis [a, b, c]", "bar [1, 2, 3]"],
  block: ["block-beta", "columns 2", "a b"],
  packet: ["packet-beta", "0-15: \"Source\"", "16-31: \"Target\""],
  kanban: ["kanban", "  todo[Todo]", "    one[Write it]"],
  architecture: ["architecture-beta", "group api(cloud)[API]", "service db(database)[Db] in api"],
  radar: ["radar-beta", "axis a, b, c", "curve one{1, 2, 3}"],
  treemap: ["treemap-beta", "\"A\"", "    \"B\": 10"],
  venn: ["venn-beta", "set A", "set B", "union A,B"],
  ishikawa: ["ishikawa-beta", "    Late delivery", "    People", "        Few drivers"],
  treeView: ["treeView-beta", "    \"root\"", "        \"child\""],
  wardley: ["wardley-beta", "title Tea", "anchor User [0.95, 0.6]", "component Cup [0.7, 0.7]", "User -> Cup"],
  swimlane: ["swimlane LR", "subgraph Sales", "  a[Order]", "end", "subgraph Store", "  b[Pack]", "end", "a --> b"],
  usecase: ["usecase", "actor User", "User --> Login"],
  cynefin: ["cynefin-beta", "complex", "  \"Probe\""],
  eventmodeling: ["eventmodeling", "", "tf 01 ui CartScreen", "tf 02 cmd AddItem", "tf 03 evt ItemAdded"],
  railroad: ["railroad-ebnf-beta", "rule = \"a\" | \"b\" ;"],
  agentflow: ["agentflow-beta", "  a[Plan] --> b[Build]"],
  json: ["json", "{\"a\": 1, \"b\": [1, 2]}"],
  yaml: ["yaml", "a: 1", "b:", "  - 2"],
};

const ATTACKS = [
  "<script>window.pwned = 1</script>",
  "<img src=x onerror=\"window.pwned = 2\">",
  "[click](javascript:window.pwned=3) ![far](https://example.com/track.png)",
  fence("mermaid", ["flowchart LR", "A[\"<img src=x onerror=window.pwned=4>\"] --> B[\"<script>window.pwned=5</script>\"]",
    "click A \"javascript:window.pwned=6\"", "click B href \"https://example.com/\""]),
  fence("mermaid", ["%%{init: {\"securityLevel\": \"loose\", \"htmlLabels\": true}}%%", "flowchart LR",
    "A[\"<a href='javascript:window.pwned=7'>x</a><iframe src=//example.com></iframe>\"]",
    "click A call alert()"]),
  fence("mermaid", ["sequenceDiagram", "participant A as <img src=x onerror=window.pwned=8>",
    "A->>A: <b onclick=window.pwned=9>hi</b>", "link A: Bad @ javascript:window.pwned=10"]),
];

const RICH = ["## A Heading", "Some *text*, **bold**, ~~gone~~, `code`, and https://example.com/a.", "",
  "> A quote", "> > nested", "> - with a list", "", "- [ ] open", "- [x] done", "    1. deeper", "",
  "| Name | What |", "|---|--:|", "| `a` | 1 |", "", "---", "",
  fence("diff", ["@@ -1 +1 @@", "-old line", "+new line"]), "",
  fence("python", ["def f():", "    return 1"]), "",
  fence("mermaid", ["flowchart LR", ...Array.from({length: 14}, (_, i) => `N${i}[Step number ${i}] --> N${i + 1}[Step number ${i + 1}]`)]),
  "", fence("mermaid", ["flowchart LR", "A -->"])].join("\n");

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({send, js, check, until, same, press, shot, problems}) => {
  await until("the cards are there", "[...document.querySelectorAll('article h3')].some((h) => h.textContent.startsWith('SIM-2:'))");
  await same("Mermaid is not loaded before a diagram", "typeof window.mermaid", "undefined");
  await js("openContext('SIM-2'); true");
  await until("the context's documents are drawn", "Boolean(document.querySelector('#context details [data-md] *'))");
  await same("nothing stays undrawn", "[...document.querySelectorAll('#context [data-md], #context [data-md-inline]')].filter((n) => n.dataset.md !== '' && !n.childNodes.length).length", 0);
  await js("document.querySelector('#context').close(); true");

  await js(`window.drawer = make("dialog", {className: "drawer", id: "trial"}, make("div", {className: "page"}));
    document.body.append(drawer); popUp(drawer); window.page = drawer.firstChild;
    window.show = (source) => { page.replaceChildren(blockMd("div", source)); drawMarkdown(page.firstChild); return true; };
    window.figures = () => [...page.querySelectorAll("figure")]; true`);

  const theme = (value) => send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value}]});
  await theme("light");
  await js(`show(${JSON.stringify(RICH)})`);
  await until("the diagrams are drawn or refused", "figures().every((f) => f.dataset.drawn !== undefined)");
  await same("Mermaid is loaded from the board", "[...document.scripts].filter((s) => s.src).map((s) => new URL(s.src).host === location.host).join()", "true");
  await same("headings, quotes, lists, tasks, a table and a rule", "['h2', 'blockquote blockquote', 'blockquote ul', 'li.task input', 'ol', '.wide table', 'hr', 's', 'a[target=_blank]'].filter((s) => !page.querySelector(s)).join()", "");
  await same("a diff colors its lines", "[...page.querySelectorAll('.language-diff span')].map((s) => s.className).join()", "at,del,add");
  await same("a wide diagram scrolls", "(() => { const d = figures()[0].querySelector('.drawing'); return d.scrollWidth > d.clientWidth; })()", true);
  await same("a broken one shows its source and says so in one line", "(() => { const f = figures()[1]; return [f.querySelector('pre').hidden, f.querySelector('.broken').textContent.startsWith(\"This diagram can't be drawn: \"), f.querySelector('.broken').textContent.includes('\\n')].join(); })()", "false,true,false");
  await js("page.querySelector('.code .copy').click(); figures()[0].querySelector('.copy').click(); true");
  await until("Copy takes the block's source", "copied.length === 2 && copied[0].startsWith('@@ -1 +1 @@\\n-old line') && copied[1].startsWith('flowchart LR\\nN0')");
  await wait(400);
  await shot("markdown");
  await js("figures()[0].querySelector('.show-source').click(); true");
  await same("its source can be shown", "figures()[0].querySelector('pre').hidden", false);
  await js("figures()[0].querySelector('.open-large').click(); true");
  await until("a diagram opens large", "document.querySelector('#large-diagram').open && Boolean(document.querySelector('#large-diagram svg'))");
  await shot("markdown-large");
  await js("document.querySelector('#large-diagram').close(); true");
  await until("and goes back when it closes", "Boolean(figures()[0].querySelector('.drawing svg'))");

  await js(`const growing = page.firstChild; page.scrollTop = 60; window.drawing = figures()[0].querySelector("svg");
    getSelection().selectAllChildren(growing.querySelector("h2")); window.was = page.scrollTop;
    growing.dataset.md += "\\n\\nAnd one more paragraph."; drawMarkdown(growing); true`);
  await same("a growing text keeps the scroll position", "page.scrollTop === was && was > 0", true);
  await same("and the selection", "String(getSelection())", "A Heading");
  await same("and what was opened, and the drawing", "[figures()[0].querySelector('pre').hidden, figures()[0].querySelector('svg') === drawing, page.textContent.includes('one more paragraph')].join()", "false,true,true");
  await same("a search still finds the source", "searchText(page).includes('**bold**')", true);

  await theme("dark");
  await wait(1500);
  await shot("markdown-dark");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await wait(500);
  await shot("markdown-phone");
  await same("nothing but the blocks scrolls sideways on a phone", "page.scrollWidth <= page.clientWidth", true);
  await send("Emulation.clearDeviceMetricsOverride");

  const all = Object.values(KINDS).map((lines) => fence("mermaid", lines)).join("\n\n");
  await js(`page.scrollTop = 0; show(${JSON.stringify(all)})`);
  for (let n = 0; n < Object.keys(KINDS).length; n++) {
    await js(`figures()[${n}].scrollIntoView(); true`);
    await until(`${Object.keys(KINDS)[n]} is tried`, `figures()[${n}].dataset.drawn !== undefined`);
  }
  const refused = await js("figures().map((f) => f.querySelector('.broken').hidden ? '' : f.querySelector('.broken').textContent)");
  check("every kind of diagram is drawn", refused.every((why) => !why),
    Object.keys(KINDS).map((name, n) => refused[n] && `${name}: ${refused[n]}`).filter(Boolean).join("; "));
  await shot("markdown-kinds");

  await js(`show(${JSON.stringify(ATTACKS.join("\n\n"))})`);
  for (let n = 0; n < 3; n++) {
    await js(`figures()[${n}].scrollIntoView(); true`);
    await until(`attack diagram ${n + 1} is tried`, `figures()[${n}].dataset.drawn !== undefined`);
  }
  await js("for (const a of page.querySelectorAll('svg a')) a.dispatchEvent(new MouseEvent('click', {bubbles: true})); for (const n of page.querySelectorAll('svg *')) n.dispatchEvent(new MouseEvent('click', {bubbles: true})); true");
  await wait(500);
  await same("no script of a text ran", "window.pwned", undefined);
  await same("no such element reaches the page", "page.querySelectorAll('script, img, iframe, image, object, embed').length", 0);
  await same("no handler either", "[...page.querySelectorAll('*')].filter((n) => [...n.attributes].some((a) => a.name.startsWith('on'))).length", 0);
  await same("every link is a web or mail address", "[...page.querySelectorAll('a')].map((a) => a.getAttribute('href') ?? a.getAttribute('xlink:href') ?? '').filter((to) => to && !/^(https?:|mailto:)/.test(to)).join()", "");
  await same("and opens without the board's page", "[...page.querySelectorAll('a')].filter((a) => (a.hasAttribute('href') || a.hasAttribute('xlink:href')) && !a.getAttribute('rel')?.includes('noopener')).length", 0);
  await shot("markdown-attacks");

  const long = Array.from({length: 1500}, (_, i) => `## Part ${i}\n\nSome *text* with \`code\` and https://example.com/${i}.\n\n- one\n- two\n\n${"word ".repeat(12)}`).join("\n\n");
  check("the long text is long", long.length >= 200000, long.length);
  const took = await js(`(() => { const began = performance.now(); show(${JSON.stringify(long)}); page.offsetHeight; return performance.now() - began; })()`);
  check("200,000 characters are shown within a second", took < 1000, `${took} ms`);
  const again = await js("(() => { const began = performance.now(); page.firstChild.dataset.md += '\\n\\nmore'; drawMarkdown(page.firstChild); page.offsetHeight; return performance.now() - began; })()");
  check("and again when it grows", again < 1000, `${again} ms`);
  check("no script errors", !problems.some((p) => !/favicon|404|Content Security Policy/.test(p)), problems.join("\n"));
}, {script});
