import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import chess
from game_insights import adaptive_time_limit_ms, opening_key, record_game_insights

class GameInsightsTests(unittest.TestCase):
    def test_adaptive_budget_respects_clock(self):
        board = chess.Board()
        fast = adaptive_time_limit_ms(board, {"wtime": 1200, "winc": 0}, 100)
        long = adaptive_time_limit_ms(board, {"wtime": 600000, "winc": 5000}, 100)
        self.assertGreaterEqual(fast, 50)
        self.assertLessEqual(fast, 1100)
        self.assertGreater(long, fast)
        self.assertLessEqual(long, 5000)

    def test_opening_key_replays_san_from_root(self):
        board = chess.Board()
        for move in ("e2e4", "e7e5", "g1f3", "b8c6"):
            board.push_uci(move)
        self.assertEqual(opening_key(board), "e4 e5 Nf3 Nc6")

    def test_persistent_summary_and_opponent_style(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "insights.json"
            with patch("game_insights.PATH", path):
                record_game_insights("OpponentA", "loss", "rapid", "e4 e5",
                    [{"capture": True, "check": False, "castle": False}], 30,
                    [{"ply": 12, "move": "g5f7", "drop_cp": 240}])
                import json
                data = json.loads(path.read_text())
                self.assertEqual(data["summary"]["losses"], 1)
                self.assertEqual(data["opponents"]["opponenta"]["style"]["captures"], 1)
                self.assertEqual(data["loss_analysis"]["tactical_drops"][0]["drop_cp"], 240)

if __name__ == "__main__":
    unittest.main()
