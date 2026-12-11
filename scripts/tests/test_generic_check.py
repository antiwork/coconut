"""The check that keeps the company out of this repository (scripts/generic_check.py)."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import generic_check  # noqa: E402


class GenericCheck(unittest.TestCase):
    def flagged(self, line):
        return [word for _, word, _ in generic_check.findings(line)]

    def test_a_line_that_names_the_company_fails(self):
        self.assertEqual(self.flagged('Gumroad pays sellers on Friday.'), ['Gumroad'])
        self.assertEqual(self.flagged('ask gumclaw'), ['gumclaw'])
        self.assertEqual(self.flagged('Sahil, 2026-12-02: make it so'), ['Sahil'])
        self.assertEqual(self.flagged('see antiwork/gumroad#9319'), ['antiwork'])
        self.assertEqual(self.flagged('see antiwork/gumroad-private#1'), ['antiwork'])

    def test_a_structural_use_passes(self):
        for line in ('bundle com.gumroad.coconut.share and group.com.gumroad.coconut',
                     'https://coconut-push.gumroad.workers.dev/v1/review/health',
                     'zone_name = "gumroad.com"', 'mail support@gumroad.com',
                     'https://github.com/antiwork/coconuts-for-work/pull/1 and antiwork/coconut#2',
                     'git clone https://github.com/slavingia/mote', '/VISION.md @slavingia',
                     'Copyright (c) Gumroad, Inc.', 'The downloaded app is not signed by Gumroad.'):
            self.assertEqual(self.flagged(line), [], line)

    def test_an_allowed_use_does_not_hide_another_word_of_the_line(self):
        self.assertEqual(self.flagged('com.gumroad.coconut is the app of Gumroad'), ['Gumroad'])
        self.assertEqual(self.flagged('antiwork/coconut-internal'), ['antiwork'])

    def test_the_number_of_the_line_is_reported(self):
        self.assertEqual(generic_check.findings('one\ntwo\nfor Antiwork\n')[0][0], 3)

    def test_each_allowed_use_has_a_reason_and_a_valid_pattern(self):
        for name, pattern, reason in generic_check.ALLOWED:
            re.compile(pattern)
            self.assertTrue(name and len(reason) > 20, name)

    def test_the_repository_passes(self):
        self.assertEqual(generic_check.main([]), 0)


if __name__ == '__main__':
    unittest.main()
