"""Unit tests for the independent self-play legality guard."""
import unittest
from types import SimpleNamespace
import chess
from generate_selfplay import validate_engine_move

class LegalityGuardTests(unittest.TestCase):
    def setUp(self):
        self.engine = SimpleNamespace(id={"name": "Fake UCI engine"})

    def test_accepts_legal_move(self):
        board = chess.Board()
        result = SimpleNamespace(move=chess.Move.from_uci("e2e4"), info={})
        self.assertEqual(validate_engine_move(board, result, self.engine, 1, "Shadowbot"), chess.Move.from_uci("e2e4"))

    def test_rejects_wrong_side_move_with_diagnostics(self):
        board = chess.Board()
        result = SimpleNamespace(move=chess.Move.from_uci("e8d8"), info={"depth": 8})
        with self.assertRaises(RuntimeError) as caught:
            validate_engine_move(board, result, self.engine, 7, "Shadowbot")
        message = str(caught.exception)
        for expected in ("Side to move: white", "FEN:", "Last move:", "Legal UCI moves", "Engine info:"):
            self.assertIn(expected, message)

    def test_rejects_missing_move(self):
        result = SimpleNamespace(move=None, info={})
        with self.assertRaisesRegex(RuntimeError, "no move"):
            validate_engine_move(chess.Board(), result, self.engine, 2, "Shadowbot")

if __name__ == "__main__":
    unittest.main()
