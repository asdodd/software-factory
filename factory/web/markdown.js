/* The board's one Markdown renderer (software-factory-402). An element with data-md (blocks) or data-md-inline
   (one line) shows that value rendered. Its text is untrusted: HTML in it stays text. */
(() => {
const SAFE = /^(https?:|mailto:)/i;
const AWAY = ' target="_blank" rel="noopener noreferrer"';

function markdownRenderer(markdownit, breaks = false) {
  const md = markdownit({html: false, linkify: true, breaks});
  const {escapeHtml} = md.utils;
  md.validateLink = (url) => SAFE.test(url.trim());
  md.linkify.set({fuzzyLink: false, fuzzyIP: false});
  md.linkify.add("www.", {
    validate(text, at) {
      const found = /^[a-z0-9_-]+(\.[a-z0-9_-]+)+([/?#][^\s<]*)?/i.exec(text.slice(at));
      return found ? found[0].replace(/[?!.,:*_~'")\]]+$/, "").length : 0;
    },
    normalize(match) { match.url = `http://${match.url}`; },
  });
  md.renderer.rules.link_open = (tokens, at, options, env, self) => {
    tokens[at].attrSet("target", "_blank");
    tokens[at].attrSet("rel", "noopener noreferrer");
    return self.renderToken(tokens, at, options);
  };
  md.renderer.rules.image = (tokens, at, options, env, self) => {
    const token = tokens[at], source = token.attrGet("src");
    const said = escapeHtml(self.renderInlineAsText(token.children, options, env) || source);
    return token.meta?.linked ? said : `<a href="${escapeHtml(source)}"${AWAY}>Picture: ${said}</a>`;
  };
  md.core.ruler.push("board", ({tokens, Token}) => {
    tokens.forEach((token, at) => {
      if (token.type !== "inline") return;
      let links = 0;
      for (const child of token.children) {
        if (child.type === "link_open") links++;
        if (child.type === "link_close") links--;
        if (child.type === "image" && links) child.meta = {linked: true};
      }
      const first = token.children[0], box = first?.type === "text" && /^\[([ xX])\](\s+|$)/.exec(first.content);
      if (!box || tokens[at - 1]?.type !== "paragraph_open" || tokens[at - 2]?.type !== "list_item_open") return;
      tokens[at - 2].attrJoin("class", "task");
      first.content = first.content.slice(box[0].length);
      const check = new Token("html_inline", "", 0);
      check.content = `<input type="checkbox" disabled${box[1] === " " ? "" : " checked"}> `;
      token.children.unshift(check);
    });
  });
  return md;
}

if (typeof document === "undefined") {
  module.exports = {markdownRenderer};
  return;
}

const NONCE = document.currentScript.nonce;
const MARKED = "[data-md], [data-md-inline]";
const UNDRAWN = "figure[data-mermaid]:not([data-drawn])";
const RENDERERS = [markdownRenderer(window.markdownit), markdownRenderer(window.markdownit, true)];
const DROPPED = /^(script|iframe|object|embed|img|image|form|input|button|textarea|link|meta|base|video|audio)$/i;
const dark = matchMedia("(prefers-color-scheme: dark)");

const sourceOf = (node) => node.dataset.md ?? node.dataset.mdInline;

/* What a search looks through: what is shown, and the Markdown as it was written. */
window.searchText = (node) =>
  [node.textContent, ...[...node.querySelectorAll(MARKED)].map(sourceOf)].join(" ");

const press = (name, text) => make("button", {type: "button", textContent: text, className: name});

function codeBox(language, pre) {
  return make("div", {className: "code"},
    make("div", {className: "code-bar"}, make("span", {textContent: language}), press("copy", "Copy")), pre);
}

function diagram(source) {
  const figure = make("figure", {},
    make("div", {className: "code-bar"}, make("span", {textContent: "mermaid"}), press("copy", "Copy"),
      press("show-source", "Show Source"), press("open-large", "Open Large")),
    make("div", {className: "drawing"}), make("p", {className: "broken", hidden: true}),
    make("pre", {}, make("code", {textContent: source})));
  figure.dataset.mermaid = source;
  figure.querySelector(".show-source").hidden = figure.querySelector(".open-large").hidden = true;
  return figure;
}

function colorDiff(code) {
  code.replaceChildren(...code.textContent.split(/(?<=\n)/).map((line) => make("span", {
    className: line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : line.startsWith("@@") ? "at" : "",
    textContent: line,
  })));
}

function decorate(content) {
  for (const pre of content.querySelectorAll("pre")) {
    const code = pre.firstElementChild, language = /language-(\S+)/.exec(code.className)?.[1] ?? "";
    if (language === "mermaid") {
      pre.replaceWith(diagram(code.textContent));
      continue;
    }
    if (language === "diff") colorDiff(code);
    const box = codeBox(language, make("pre"));
    pre.replaceWith(box);
    box.lastChild.replaceWith(pre);
  }
  for (const table of content.querySelectorAll("table")) {
    const wide = make("div", {className: "wide"});
    table.replaceWith(wide);
    wide.append(table);
  }
}

function drawMarkdown(node) {
  const source = sourceOf(node), inline = node.dataset.md === undefined;
  if (source === undefined || node.drawnFrom === source) return;
  const renderer = RENDERERS[node.dataset.breaks === undefined ? 0 : 1];
  const fresh = document.createElement("template");
  fresh.innerHTML = inline ? renderer.renderInline(source) : renderer.render(source);
  if (!inline) decorate(fresh.content);
  fill(node, document.importNode(fresh.content, true));
  node.drawnFrom = source;
  for (const figure of node.querySelectorAll(UNDRAWN)) inView.observe(figure);
}
window.drawMarkdown = drawMarkdown;

let loading, queue = Promise.resolve(), drawn = 0;

function configure() {
  window.mermaid.initialize({
    startOnLoad: false, securityLevel: "strict", htmlLabels: false, flowchart: {htmlLabels: false},
    suppressErrorRendering: true, theme: dark.matches ? "dark" : "default",
    secure: ["secure", "securityLevel", "startOnLoad", "maxTextSize", "suppressErrorRendering", "maxEdges",
      "htmlLabels", "flowchart", "theme", "themeCSS", "themeVariables", "fontFamily", "altFontFamily", "dompurifyConfig"],
  });
}

function load() {
  return loading ??= new Promise((done, failed) => {
    const script = make("script", {src: "web/mermaid.min.js", nonce: NONCE});
    script.onload = () => { configure(); done(); };
    script.onerror = () => {
      loading = undefined;
      script.remove();
      failed(new Error("Mermaid could not be loaded from the board"));
    };
    document.head.append(script);
  });
}

/* Mermaid's strict level cleans its drawing already. This holds it to the board's own rules for links and pictures. */
function cleaned(svg) {
  const holder = document.createElement("template");
  holder.innerHTML = svg;
  for (const node of holder.content.querySelectorAll("*")) {
    if (DROPPED.test(node.localName)) {
      node.remove();
      continue;
    }
    for (const {name, value} of [...node.attributes]) {
      const goes = /^(href|xlink:href|src|action|formaction)$/i.test(name);
      if (/^on/i.test(name) || goes && !SAFE.test(value) && !value.startsWith("#")) node.removeAttribute(name);
    }
    if (node.localName === "a") {
      node.setAttribute("target", "_blank");
      node.setAttribute("rel", "noopener noreferrer");
    }
  }
  const drawing = holder.content.querySelector("svg");
  const width = Number(drawing.getAttribute("viewBox")?.split(/[\s,]+/)[2]);
  if (width) {
    drawing.setAttribute("width", width);
    drawing.removeAttribute("height");
    drawing.style.maxWidth = "none";
  }
  return drawing;
}

function draw(figure) {
  queue = queue.then(async () => {
    if (!figure.isConnected) return;
    const [drawing, broken, source] = [".drawing", ".broken", "pre"].map((one) => figure.querySelector(one));
    try {
      await load();
      const {svg} = await window.mermaid.render(`md-mermaid-${++drawn}`, figure.dataset.mermaid);
      drawing.replaceChildren(document.importNode(cleaned(svg), true));
      broken.hidden = true;
      source.hidden = true;
      figure.querySelector(".show-source").hidden = figure.querySelector(".open-large").hidden = false;
    } catch (error) {
      const why = String(error?.message ?? error).split("\n")[0].replace(/:$/, "").slice(0, 160);
      broken.textContent = `This diagram can't be drawn: ${why}`;
      broken.hidden = false;
      source.hidden = false;
    }
    figure.dataset.drawn = "";
  });
}

const inView = new IntersectionObserver((entries) => {
  for (const {isIntersecting, target} of entries) {
    if (!isIntersecting) continue;
    inView.unobserve(target);
    draw(target);
  }
});

dark.addEventListener("change", () => {
  if (!window.mermaid) return;
  configure();
  for (const figure of document.querySelectorAll("figure[data-drawn]")) draw(figure);
});

const large = document.querySelector("#large-diagram");
let cameFrom = null;
large.addEventListener("close", () => {
  const drawing = large.querySelector("svg");
  if (!drawing) return;
  drawing.style.minWidth = "";
  cameFrom.replaceChildren(drawing);
});

document.addEventListener("click", async (event) => {
  const button = event.target.closest?.(".code-bar button");
  if (!button) return;
  const block = button.closest(".code, figure");
  if (button.matches(".copy")) {
    await navigator.clipboard.writeText(block.querySelector("code").textContent);
    button.textContent = "Copied";
    setTimeout(() => { button.textContent = "Copy"; }, 2000);
  } else if (button.matches(".show-source")) {
    const source = block.querySelector("pre");
    source.hidden = !source.hidden;
    button.textContent = source.hidden ? "Show Source" : "Hide Source";
  } else {
    cameFrom = block.querySelector(".drawing");
    const drawing = cameFrom.querySelector("svg");
    if (!drawing) return;
    drawing.style.minWidth = "100%";
    large.querySelector(".page").replaceChildren(drawing);
    popUp(large);
  }
});

new MutationObserver((changes) => {
  for (const {type, target, addedNodes} of changes) {
    if (type === "attributes") drawMarkdown(target);
    for (const node of addedNodes) {
      if (node.nodeType !== Node.ELEMENT_NODE) continue;
      if (node.matches(MARKED)) drawMarkdown(node);
      node.querySelectorAll(MARKED).forEach(drawMarkdown);
    }
  }
}).observe(document.body, {subtree: true, childList: true, attributeFilter: ["data-md", "data-md-inline"]});
})();
