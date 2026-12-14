"""Run with python -m unittest dev_tools.chess_arakawa_checks."""
import unittest

from tasks.Chess.strategy.arakawa import deployment_priorities


class ArakawaChecks(unittest.TestCase):
    def choices(self, deployed, hand, capacity, emblems=None):
        scores = deployment_priorities(
            set(deployed), hand, capacity,
            lambda name: (None, (emblems or {}).get(name), None),
        )
        return {name for name, score in scores.items() if score == max(scores.values())}

    def test_two_arakawa_before_echo(self):
        self.assertEqual(self.choices(['kappa'], ['kujira', 'shouzu'], 2), {'shouzu'})

    def test_plan_four_with_two_spaces(self):
        self.assertEqual(self.choices(['kappa', 'shouzu'],
                                     ['kujira', 'umibouzu', 'kingyohime'], 4), {'umibouzu'})

    def test_echo_before_fire(self):
        self.assertEqual(self.choices(['kappa', 'zashiki_Warashi'],
                                     ['kaoru', 'kujira'], 3), {'kujira'})

    def test_equal_protection_and_fire(self):
        self.assertEqual(self.choices(['shouzu', 'zashiki_Warashi'],
                                     ['kaoru', 'kujira'], 3), {'kaoru', 'kujira'})

    def test_six_only_at_eight_and_count_emblems(self):
        board = ['kappa', 'shouzu', 'umibouzu', 'kingyohime', 'zashiki_Warashi', 'kujira']
        hand = ['arakawa_no_nushi', 'kaoru']
        self.assertEqual(self.choices(board, hand, 7), {'kaoru'})
        self.assertEqual(self.choices(board, hand, 8), {'arakawa_no_nushi'})
        self.assertEqual(self.choices(board, hand, 8, {'kujira': '荒川纹章'}), {'kaoru'})
        self.assertEqual(self.choices(board, hand, 7, {'shouzu': '回响纹章'}), {'arakawa_no_nushi'})

    def test_no_space(self):
        self.assertEqual(self.choices(['shouzu', 'kappa'], ['kaoru'], 2), set())
