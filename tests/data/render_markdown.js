// Renders each source read from standard input, as JSON, with the board's own renderer. anyLink lets CommonMark's
// examples, which mostly use relative addresses, test the parsing on its own.
const path = require("node:path");
const web = path.join(__dirname, "..", "..", "factory", "web");
const markdownit = require(path.join(web, "markdown-it.min.js"));
const {markdownRenderer} = require(path.join(web, "markdown.js"));
const {sources, breaks, anyLink} = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const renderer = markdownRenderer(markdownit, breaks);
if (anyLink) renderer.validateLink = () => true;
const began = performance.now();
const shown = sources.map((source) => renderer.render(source));
if (process.argv.includes("--timed")) process.stderr.write(String(performance.now() - began));
process.stdout.write(JSON.stringify(shown));
