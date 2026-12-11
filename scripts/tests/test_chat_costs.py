"""The cost of a chat for the app (backend/coconut/usage.py, chat_costs)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))

from coconut.usage import TOKEN_FIELDS, chat_costs  # noqa: E402


def run(turn, started, ended, cost, model='claude-fable-5-2', **tokens):
    return dict({field: 0 for field in TOKEN_FIELDS}, turn_id=turn, model=model, provider='anthropic', cost_usd=cost,
                started_at=started, ended_at=ended, **tokens)


class ChatCosts(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def test_each_turn_names_its_last_reply_and_the_chat_has_the_total(self):
        costs = chat_costs([run('b', 200, 260, 0.5, input_tokens=10, output_tokens=5),
                            run('a', 100, 130, 0.25, cache_read_tokens=1000)],
                           [('first', 110), ('second', 131), ('third', 255)], self.root)
        self.assertEqual([turn['message'] for turn in costs['turns']], ['second', 'third'])
        self.assertEqual(costs['cost_usd'], 0.75)
        self.assertEqual(costs['tokens'], 1015)
        self.assertEqual(costs['turns'][0]['seconds'], 30)
        self.assertTrue(costs['cost_known'])
        self.assertFalse(costs['cost_estimated'])

    def test_a_turn_without_a_reply_counts_in_the_total(self):
        costs = chat_costs([run('a', 100, 130, 0.25)], [('late', 500)], self.root)
        self.assertEqual(costs['turns'][0]['message'], None)
        self.assertEqual(costs['cost_usd'], 0.25)

    def test_a_turn_without_a_price_has_no_cost(self):
        costs = chat_costs([run('a', 100, 130, None, model='no-such-model', input_tokens=7)], [('r', 120)], self.root)
        self.assertEqual(costs['turns'][0]['cost_usd'], None)
        self.assertFalse(costs['cost_known'])
        self.assertEqual(costs['turns'][0]['split'], None)
        self.assertEqual(costs['tokens'], 7)

    def test_a_price_of_the_data_folder_makes_an_estimate(self):
        Path(self.root, 'prices.json').write_text(
            '{"models": [{"model": "m", "provider": "*", "input": 2, "output": 10, "cache_read": 0, "cache_write": 0}]}')
        costs = chat_costs([run('a', 100, 130, None, model='m', input_tokens=1_000_000, output_tokens=100_000)],
                           [('r', 120)], self.root)
        self.assertEqual(costs['turns'][0]['cost_usd'], 3.0)
        self.assertTrue(costs['turns'][0]['estimated'])
        self.assertTrue(costs['cost_estimated'])
        self.assertEqual(costs['turns'][0]['split']['input_tokens'], 2.0)
        self.assertEqual(costs['turns'][0]['split']['output_tokens'], 1.0)

    def test_the_split_of_a_cost_that_the_harness_gave_adds_up_to_it(self):
        costs = chat_costs([run('a', 100, 130, 1.0, input_tokens=100_000, output_tokens=5_000)], [], self.root)
        split = costs['turns'][0]['split']
        self.assertAlmostEqual(sum(split.values()), 1.0, places=3)
        self.assertEqual(split['input_tokens'], 0.8)

    def test_a_turn_that_names_no_model_takes_the_model_of_its_chat(self):
        Path(self.root, 'prices.json').write_text(
            '{"models": [{"model": "m", "provider": "*", "input": 2, "output": 10, "cache_read": 0, "cache_write": 0}]}')
        first = dict(run('a', 100, 130, None, model='m', input_tokens=1_000_000), chat_id='c', harness='mote')
        later = dict(run('b', 200, 230, None, model='', input_tokens=500_000), chat_id='c', harness='mote', provider='')
        other = dict(run('x', 150, 160, None, model='', input_tokens=500_000), chat_id='d', harness='mote', provider='')
        costs = chat_costs([first, later], [], self.root)
        self.assertEqual([turn['model'] for turn in costs['turns']], ['m', 'm'])
        self.assertEqual([turn['cost_usd'] for turn in costs['turns']], [2.0, 1.0])
        self.assertTrue(costs['turns'][1]['estimated'])
        self.assertEqual(chat_costs([other], [], self.root)['turns'][0]['cost_usd'], None)

    def test_a_first_turn_without_a_model_takes_the_model_of_the_next_turn(self):
        Path(self.root, 'prices.json').write_text(
            '{"models": [{"model": "m", "provider": "*", "input": 2, "output": 10, "cache_read": 0, "cache_write": 0}]}')
        first = dict(run('a', 100, 130, None, model='', input_tokens=1_000_000), chat_id='c', harness='mote', provider='')
        later = dict(run('b', 200, 230, None, model='m', input_tokens=500_000), chat_id='c', harness='mote')
        self.assertEqual(chat_costs([first, later], [], self.root)['turns'][0]['cost_usd'], 2.0)

    def test_a_reply_after_the_start_of_the_next_turn_is_of_that_turn(self):
        costs = chat_costs([run('a', 100, 130, 0.1), run('b', 131, 135, 0.2)], [('only', 132)], self.root)
        self.assertEqual([turn['message'] for turn in costs['turns']], [None, 'only'])


if __name__ == '__main__':
    unittest.main()
