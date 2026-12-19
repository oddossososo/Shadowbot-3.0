"""Regression tests for Shadowbot's experience-memory policy."""
import unittest
from unittest.mock import patch

import chess
import learning


class LearningMemoryTests(unittest.TestCase):
    def test_irrelevant_en_passant_target_is_normalized(self):
        with_ep = "8/8/8/8/8/8/4P3/4K2k b - e3 0 1"
        without_ep = "8/8/8/8/8/8/4P3/4K2k b - - 0 1"
        self.assertEqual(learning._position_key(with_ep),
                         learning._position_key(without_ep))

    def test_legal_en_passant_target_is_preserved(self):
        with_ep = "8/8/8/8/3pP3/8/8/4K2k b - e3 0 1"
        without_ep = "8/8/8/8/3pP3/8/8/4K2k b - - 0 1"
        self.assertNotEqual(learning._position_key(with_ep),
                            learning._position_key(without_ep))

    def test_experience_move_requires_five_games_by_default(self):
        board = chess.Board()
        move = chess.Move.from_uci("e2e4")
        entries = {"e2e4": {"w": 3, "d": 1, "l": 0}}
        with patch.object(learning, "_position_entries", return_value=entries):
            self.assertIsNone(learning.suggest_move(board, [move]))
        entries["e2e4"] = {"w": 4, "d": 1, "l": 0}
        with patch.object(learning, "_position_entries", return_value=entries):
            self.assertEqual(learning.suggest_move(board, [move]), move)

    def test_experience_move_must_be_legal(self):
        board = chess.Board()
        illegal = chess.Move.from_uci("e2e5")
        entries = {"e2e5": {"w": 10, "d": 0, "l": 0}}
        with patch.object(learning, "_position_entries", return_value=entries):
            self.assertIsNone(learning.suggest_move(board, [illegal]))


if __name__ == "__main__":
    unittest.main()
