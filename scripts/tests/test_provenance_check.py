"""The check that each commit says which model wrote it (scripts/provenance_check.py).

    python3 -m unittest scripts.tests.test_provenance_check
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import provenance_check  # noqa: E402

BLOCK = 'AI-Model: claude-opus-5-5\nAI-Provider: Anthropic\nAI-Prompt: Let a person give a chat a color.'
MESSAGE = f'Let a person give a chat a color\n\nThe choice is in layout.json.\n\nDesign rules: none broken\n\n{BLOCK}'


class ProvenanceCheck(unittest.TestCase):
    def test_a_message_that_ends_with_the_block_passes(self):
        self.assertEqual(provenance_check.fault(MESSAGE), '')
        self.assertEqual(provenance_check.fault(MESSAGE.replace('\n', '\r\n')), '')

    def test_each_prompt_has_its_line_and_a_long_prompt_goes_on(self):
        message = f'{MESSAGE}\nAI-Prompt: Keep the choice in layout.json,\n  as the bar does.'
        self.assertEqual(provenance_check.fault(message), '')
        self.assertEqual(provenance_check.block(message)[-1],
                         ('AI-Prompt', 'Keep the choice in layout.json, as the bar does.'))

    def test_a_trailer_for_a_person_can_stand_in_the_block(self):
        self.assertEqual(provenance_check.fault(f'{MESSAGE}\nCo-authored-by: A Person <person>'), '')

    def test_a_change_that_no_model_wrote_says_none_and_nothing_else(self):
        self.assertEqual(provenance_check.fault('Fix a word\n\nAI-Model: none'), '')
        self.assertNotEqual(provenance_check.fault('Fix a word\n\nAI-Model: none\nAI-Prompt: Fix the word in the bar.'), '')
        self.assertNotEqual(provenance_check.fault('Fix a word\n\nAI-Model: none\nAI-Model: gpt-5.4'), '')

    def test_a_message_without_the_block_fails(self):
        for message in ('', 'Fix a word', 'Fix a word\n\nDesign rules: none broken',
                        'Fix a word\n\nCo-Authored-By: A Model <model>'):
            self.assertIn('does not end', provenance_check.fault(message), message)

    def test_the_block_is_the_last_paragraph(self):
        self.assertIn('not the last paragraph', provenance_check.fault(f'Fix a word\n\n{BLOCK}\n\nDesign rules: none broken'))
        self.assertNotEqual(provenance_check.fault(f'Fix a word\n\nA model wrote this.\n{BLOCK}'), '')

    def test_a_part_that_is_missing_or_a_placeholder_fails(self):
        for block in ('AI-Model: gpt-5.4\nAI-Prompt: Fix the word in the bar.',
                      'AI-Model: gpt-5.4\nAI-Provider: OpenAI',
                      'AI-Provider: OpenAI\nAI-Prompt: Fix the word in the bar.',
                      'AI-Model: <exact model id>\nAI-Provider: OpenAI\nAI-Prompt: Fix the word in the bar.',
                      'AI-Model: gpt-5.4\nAI-Provider: <who served it>\nAI-Prompt: Fix the word in the bar.',
                      'AI-Model: gpt-5.4\nAI-Provider: OpenAI\nAI-Prompt: <the prompt>',
                      'AI-Model: gpt-5.4\nAI-Provider: OpenAI\nAI-Prompt: fix it'):
            self.assertNotEqual(provenance_check.fault(f'Fix a word\n\n{block}'), '', block)

    def test_a_prompt_with_a_sensitive_value_fails(self):
        for prompt, kind in (('Send the invoice to jo@example.com today.', 'mail address'),
                             ('Call +1 (415) 555-0100 when the relay is down.', 'phone number'),
                             ('Use sk_live_abcdefghijklmnop1234 for the test.', 'key'),
                             ('Push with ghp_abcdefghijklmnopqrstuvwx12.', 'key'),
                             ('Sign in with password: hunter2hunter2.', 'key')):
            self.assertIn(kind, provenance_check.fault(f'{MESSAGE}\nAI-Prompt: {prompt}'), prompt)

    def test_a_redacted_value_a_date_a_short_commit_and_an_amount_pass(self):
        for prompt in ('Send the invoice to [redacted] today.', 'The owner said it on 2026-12-10, at 2026-12-10 09:30.',
                       'Review pull request 700 at c3a826c309.', 'Stop the build at 500 MB and 25000 rows a day.',
                       '(summarised) Asked to fix a fault that one customer reported, with the details of the account.'):
            self.assertEqual(provenance_check.fault(f'{MESSAGE}\nAI-Prompt: {prompt}'), '', prompt)

    def test_a_description_with_no_block_passes_and_one_with_a_block_follows_the_rules(self):
        self.assertEqual(provenance_check.description_fault('## What changes\n\nA color for a chat.'), '')
        self.assertEqual(provenance_check.description_fault(f'<!-- AI-Model: <exact model id> -->\n\nA color.'), '')
        self.assertEqual(provenance_check.description_fault(f'## What changes\n\nA color.\n\n{BLOCK}'), '')
        self.assertNotEqual(provenance_check.description_fault(f'{BLOCK}\n\nA color for a chat.'), '')
        self.assertIn('mail address', provenance_check.description_fault(f'A color.\n\n{BLOCK}\nAI-Prompt: Ask jo@example.com.'))

    def test_the_comments_of_the_editor_are_not_the_message(self):
        text = f'{MESSAGE}\n\n# Please enter the commit message.\n# On branch topic\n{provenance_check.SCISSORS}\ndiff --git a b\n'
        self.assertEqual(provenance_check.fault(provenance_check.written(text)), '')


if __name__ == '__main__':
    unittest.main()
