"""Which words of a task's text are the kit's skills, and how they are put on the page."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import skill_tags


def named(text: str) -> list[str]:
    return [name for _, _, name in skill_tags.mentions(text)]


class SkillTagsTest(unittest.TestCase):
    def test_a_name_that_is_no_ordinary_word_counts_anywhere(self):
        self.assertEqual(named("Run unslop on the docs."), ["unslop"])
        self.assertEqual(named("Then writing-for-agents, for AGENTS.md"), ["writing-for-agents"])

    def test_an_ordinary_word_is_no_skill(self):
        for text in (
            "Review the design and say how to deploy it",
            "Find loose type-safety and missing rate-limit handling",
            "Which skills do we lack? Review them.",
            "Improve our design skills",
            "A skill in review",
            "Compare the models: research shows it",
        ):
            with self.subTest(text):
                self.assertEqual(named(text), [])

    def test_an_ordinary_word_counts_when_the_text_says_it_is_a_skill(self):
        for text, found in (
            ("Run the retro skill", ["retro"]),
            ("Use the skill retro", ["retro"]),
            ("Follow the review and design skills", ["review", "design"]),
            ("Try /how, then `deploy`", ["how", "deploy"]),
            (
                "These skills where they fit: review to read it, type-safety for types, and design for AGENTS.md.",
                ["review", "type-safety", "design"],
            ),
            ("Use these skills: retro, review.", ["retro", "review"]),
        ):
            with self.subTest(text):
                self.assertEqual(named(text), found)

    def test_a_name_inside_a_path_or_a_longer_word_is_no_skill(self):
        for text in (".claude/skills/retro/SKILL.md", "unslop.py", "my-unslop", "https://x.test/review", "Unslopped"):
            with self.subTest(text):
                self.assertEqual(named(text), [])

    def test_only_skills_of_the_kit_count(self):
        self.assertEqual(named("Run the frobnicate skill and /nothing"), [])

    def test_a_kit_without_skills_tags_nothing(self):
        for cached in (skill_tags.skills, skill_tags.patterns):
            cached.cache_clear()
            self.addCleanup(cached.cache_clear)
        with tempfile.TemporaryDirectory() as empty, mock.patch.object(skill_tags, "SKILLS", Path(empty)):
            self.assertEqual(skill_tags.tagged("Run unslop, then /retro"), ("Run unslop, then /retro", set()))

    def test_a_tag_shows_the_name_and_says_what_the_skill_does(self):
        html, shown = skill_tags.tagged("Use `unslop` on <b>docs</b>")
        self.assertEqual(shown, {"unslop"})
        self.assertEqual(
            html,
            'Use <span class="skill" title="A skill of the factory: Remove AI writing patterns from prose.">'
            "unslop</span> on &lt;b&gt;docs&lt;/b&gt;",
        )

    def test_every_skill_has_a_description_for_its_tag(self):
        for name, said in skill_tags.skills().items():
            with self.subTest(name):
                self.assertRegex(said, r"^A skill of the factory: \w.{10,}")

    def test_cut_text_leaves_out_a_name_the_cut_would_break(self):
        html, shown = skill_tags.tagged("Tidy up with unslop today", 17)
        self.assertEqual((html, shown), ("Tidy up with\u2026", set()))
        html, shown = skill_tags.tagged("Tidy up with unslop today", 20)
        self.assertEqual(shown, {"unslop"})
        self.assertTrue(html.endswith("</span>\u2026"))


if __name__ == "__main__":
    unittest.main()
