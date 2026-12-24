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


    def test_outcome_memory_requires_five_games_and_converts_to_white_pov(self):
        import json
        import tempfile
        from pathlib import Path

        # White to move: the bot's recorded wins should produce a positive White score.
        memory = {
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -": {
                "e2e4": {"w": 5, "d": 0, "l": 0}
            },
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq -": {
                # Five completed games meet the loader threshold; Black POV is
                # inverted to White POV by _load_outcome_targets.
                "e7e5": {"w": 5, "d": 0, "l": 0}
            },
            "8/8/8/8/8/8/4P3/4K2k w - -": {
                "e2e3": {"w": 2, "d": 0, "l": 0}
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "move-results.json"
            path.write_text(json.dumps(memory), encoding="utf-8")
            targets = learning._load_outcome_targets(path, min_games=5)

        white_key = learning._position_key("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -")
        black_key = learning._position_key("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq -")
        self.assertGreater(targets[white_key]["outcome_cp_white"], 0)
        self.assertLess(targets[black_key]["outcome_cp_white"], 0)
        self.assertNotIn(learning._position_key("8/8/8/8/8/8/4P3/4K2k w - -"), targets)



if __name__ == "__main__":
    unittest.main()
