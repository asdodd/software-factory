import json
import re
import subprocess
import unittest
from pathlib import Path

DATA = Path(__file__).parent / "data"
LEFT_OUT = {"HTML blocks", "Raw HTML", "Images"}
BARE_ADDRESSES = {602, 608, 611, 612}
RAW_HTML = {21, 31, 308, 309, 344, 476, 477, 642, 643}
OURS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "em", "strong", "code", "pre", "blockquote", "ul", "ol", "li", "a"}
OURS |= {"br", "hr"}


def render(*sources: str, breaks: bool = False, any_link: bool = False) -> list[str]:
    asked = json.dumps({"sources": sources, "breaks": breaks, "anyLink": any_link})
    done = subprocess.run(
        ["node", str(DATA / "render_markdown.js")], input=asked, capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout)


def plain(html: str) -> str:
    """Without what the board adds to a link, and written one way where HTML allows two."""
    html = html.replace(' target="_blank" rel="noopener noreferrer"', "").replace(" />", ">")
    return html.replace("<blockquote>\n</blockquote>", "<blockquote></blockquote>")


def supported(example: dict) -> bool:
    """Not the parts left out on purpose: HTML stays text, pictures become links, bare addresses are links."""
    tags = set(re.findall(r"</?([a-zA-Z][\w-]*)", example["html"]))
    return example["section"] not in LEFT_OUT and tags <= OURS and example["example"] not in BARE_ADDRESSES | RAW_HTML


class CommonMarkTest(unittest.TestCase):
    def test_the_examples_of_the_specification(self) -> None:
        spec = json.loads((DATA / "commonmark-0.31.2.json").read_text(encoding="utf-8"))
        examples = [one for one in spec if supported(one)]
        self.assertGreater(len(examples), 500)
        for example, got in zip(examples, render(*(one["markdown"] for one in examples), any_link=True), strict=True):
            with self.subTest(example["example"], section=example["section"]):
                self.assertEqual(plain(got), plain(example["html"]))


class GitHubAdditionsTest(unittest.TestCase):
    def test_tables_strikethrough_task_lists_and_bare_links(self) -> None:
        table, struck, tasks, bare = render(
            "| a | b |\n|:--|--:|\n| 1 | `x` |",
            "~~gone~~",
            "- [ ] open\n- [x] done\n  - [X] nested\n\n[ ] not in a list",
            "see www.example.com/a, https://example.org and me@example.com. factory.py and example.com stay.",
        )
        self.assertIn('<th style="text-align:left">a</th>', table)
        self.assertIn("<s>gone</s>", struck)
        self.assertEqual(tasks.count('<input type="checkbox" disabled> '), 1)
        self.assertEqual(tasks.count('<input type="checkbox" disabled checked> '), 2)
        self.assertIn("<p>[ ] not in a list</p>", tasks)
        self.assertEqual(
            re.findall(r'href="([^"]+)"', bare),
            ["http://www.example.com/a", "https://example.org", "mailto:me@example.com"],
        )

    def test_a_message_keeps_its_lines_and_a_document_joins_them(self) -> None:
        self.assertEqual(render("one\ntwo"), ["<p>one\ntwo</p>\n"])
        self.assertEqual(render("one\ntwo", breaks=True), ["<p>one<br>\ntwo</p>\n"])

    def test_a_code_block_says_its_language(self) -> None:
        self.assertIn('<code class="language-python">', render("```python\nx = 1\n```")[0])


class UntrustedTest(unittest.TestCase):
    def test_no_html_from_a_text_becomes_html(self) -> None:
        for got in render(
            "<script>alert(1)</script>",
            'a <img src=x onerror="alert(1)"> b',
            "- [ ] <iframe src=//evil></iframe>",
            '```"><script>alert(1)</script>\nx\n```',
            "[a](https://example.com '\"><script>')",
            '![" onerror="alert(1)](https://example.com/a.png)',
        ):
            with self.subTest(got):
                self.assertNotRegex(got, r"<(script|img|iframe)|<[^>]*\son\w+=")

    def test_only_web_and_mail_addresses_are_links(self) -> None:
        for source in (
            "[a](javascript:alert(1))",
            "[a](JaVaScRiPt:alert(1))",
            "[a](&#106;avascript:alert(1))",
            "[a](vbscript:x)",
            "[a](data:text/html,<b>)",
            "[a](file:///etc/passwd)",
            "[a](ftp://example.com)",
            "[a](//example.com)",
            "[a](/relative)",
            "<javascript:alert(1)>",
            "![a](data:image/png;base64,AA==)",
            "[a]: javascript:alert(1)\n\n[a]",
        ):
            with self.subTest(source):
                self.assertNotIn("<a ", render(source)[0])

    def test_a_link_opens_without_access_to_the_board(self) -> None:
        got = render("[a](https://example.com) <mailto:a@example.com>")[0]
        self.assertEqual(got.count('target="_blank" rel="noopener noreferrer"'), 2)

    def test_a_picture_from_elsewhere_is_a_link_to_it(self) -> None:
        alone, inside = render(
            "![the chart](https://example.com/a.png)", "[![badge](https://example.com/b.png)](https://example.com)"
        )
        self.assertIn('href="https://example.com/a.png"', alone)
        self.assertIn(">Picture: the chart</a>", alone)
        self.assertEqual(inside.count("<a "), 1)
        self.assertNotIn("<img", alone + inside)


class SpeedTest(unittest.TestCase):
    def test_200_000_characters_render_within_a_second(self) -> None:
        piece = (
            "## Part\n\nSome *text* with `code` and https://example.com/x.\n\n- [ ] one\n- two\n\n| a |\n|---|\n| 1 |\n"
        )
        source = piece * (200_000 // len(piece) + 1)
        done = subprocess.run(
            ["node", str(DATA / "render_markdown.js"), "--timed"],
            input=json.dumps({"sources": [source], "breaks": False, "anyLink": False}),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertLess(float(done.stderr), 1000)


if __name__ == "__main__":
    unittest.main()
