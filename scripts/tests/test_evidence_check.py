"""The check of the before and after pictures of a pull request.

    python3 -m unittest discover -s scripts/tests
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import evidence_check  # noqa: E402

PICTURES = ('| Light | ![before](https://github.com/user-attachments/assets/1b-2c) | '
            '![after](https://github.com/user-attachments/assets/3d-4e) |')


class EvidenceCheck(unittest.TestCase):
    def test_a_change_of_the_service_needs_no_picture(self):
        self.assertEqual(evidence_check.fault(['backend/coconut/service.py', 'docs/exact.md'], ''), '')

    def test_a_test_or_a_note_beside_the_app_needs_no_picture(self):
        self.assertEqual(evidence_check.fault(['exact/app.test.contract', 'site/README.md'], ''), '')

    def test_a_change_of_a_screen_without_pictures_fails(self):
        self.assertIn('exact/app.contract', evidence_check.fault(['exact/app.contract'], 'It looks better now.'))

    def test_one_picture_is_not_before_and_after(self):
        body = '![after](https://github.com/user-attachments/assets/1b-2c)'
        self.assertNotEqual(evidence_check.fault(['site/index.html'], body), '')

    def test_two_pictures_pass(self):
        self.assertEqual(evidence_check.fault(['exact/app.contract', 'site/index.html'], PICTURES), '')

    def test_the_pictures_of_the_template_comment_do_not_count(self):
        body = '<!-- ![a](https://x.test/a.png) ![b](https://x.test/b.png) -->'
        self.assertNotEqual(evidence_check.fault(['exact/app.ts'], body), '')

    def test_the_line_for_no_visible_change_passes_only_with_a_reason(self):
        self.assertEqual(evidence_check.fault(
            ['exact/app.ts'], 'Before/After: nothing a person sees changes (the data module retries a request)'), '')
        self.assertNotEqual(evidence_check.fault(
            ['exact/app.ts'], 'Before/After: nothing a person sees changes (<why>)'), '')


if __name__ == '__main__':
    unittest.main()
