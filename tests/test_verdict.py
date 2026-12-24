"""Review files as small models write them."""

import unittest

from factory.verdict import Verdict, read_verdict

MAJOR, MINOR, CLEAN = Verdict(True, True), Verdict(False, True), Verdict(False, False)
FIRST = '```json\n{"verdict": "changes_needed", "findings": [{"severity": "blocking"}]}\n```\n'


class VerdictTest(unittest.TestCase):
    def test_the_block_decides_whatever_the_prose_around_it_says(self):
        block = '```json\n{"verdict": "approve", "findings": [\n {"severity": "minor", "issue": "a {b}"}\n]}\n```\n'
        self.assertEqual(read_verdict(f"{block}\n## Summary\n\n- Verdict: approve. No blocking findings.\n"), MINOR)
        self.assertEqual(read_verdict('{"verdict": "approve", "findings": []}\nminor: a dropped one'), CLEAN)

    def test_prose_is_read_when_there_is_no_block_or_it_is_broken(self):
        self.assertEqual(read_verdict("Verdict: changes_needed\n\nFindings\n- blocking, spec, a.js:54: wrong"), MAJOR)
        self.assertEqual(read_verdict("**Verdict:** approve\n\n- minor, standards, a.js:4: a name"), MINOR)
        self.assertEqual(read_verdict("**Verdict:** approve\n\nBlocking: 0\nMinor: none"), CLEAN)
        self.assertEqual(read_verdict('{"verdict": "changes_needed", "findings": [{"issue": "cut'), MAJOR)

    def test_a_second_review_is_not_judged_by_the_first(self):
        self.assertEqual(read_verdict(f'{FIRST}\n{{"verdict": "approve", "findings": []}}', FIRST), CLEAN)
        self.assertEqual(read_verdict(f"{FIRST}\n## Second review\n\nVerdict: approve.", FIRST), CLEAN)
        self.assertIsNone(read_verdict(FIRST, FIRST))
        self.assertIsNone(read_verdict("I could not reach the MR."))
