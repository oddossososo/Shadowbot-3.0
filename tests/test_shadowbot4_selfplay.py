import random
import unittest

import chess

from shadowbot4.generate_selfplay import apply_random_opening


class SelfPlayOpeningTests(unittest.TestCase):
    def test_opening_is_reproducible_for_a_seed(self):
        first = chess.Board()
        second = chess.Board()
        self.assertEqual(
            apply_random_opening(first, random.Random(42)),
            apply_random_opening(second, random.Random(42)),
        )
        self.assertEqual(first.fen(), second.fen())

    def test_different_seeds_create_position_diversity(self):
        positions = set()
        for seed in range(20):
            board = chess.Board()
            apply_random_opening(board, random.Random(seed))
            positions.add(board.fen())
        self.assertGreaterEqual(len(positions), 18)

    def test_opening_range_is_validated(self):
        with self.assertRaises(ValueError):
            apply_random_opening(chess.Board(), random.Random(1), 8, 4)


if __name__ == "__main__":
    unittest.main()
