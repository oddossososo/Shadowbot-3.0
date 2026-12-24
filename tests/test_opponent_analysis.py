"""Tests for PGN opponent-pattern analysis."""
import tempfile
import unittest
from pathlib import Path

from tools.analyze_opponents import analyse


class OpponentAnalysisTests(unittest.TestCase):
    def test_groups_results_and_opponent_moves(self):
        pgn = """[Event "test"]
[White "Shadowbot"]
[Black "Rival"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 1-0

[Event "test"]
[White "Rival"]
[Black "Shadowbot"]
[Result "0-1"]

1. d4 d5 2. c4 e6 0-1
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "games.pgn"
            path.write_text(pgn, encoding="utf-8")
            report = analyse([path], opening_plies=4)
        rival = report["opponents"]["Rival"]
        self.assertEqual(report["games_analysed"], 2)
        self.assertEqual((rival["wins"], rival["draws"], rival["losses"]), (2, 0, 0))
        self.assertEqual(rival["score_pct"], 100.0)
        # Opponent is Black in game one and White in game two.
        self.assertIn("e5", [m["san"] for m in rival["frequent_moves_by_ply"]["2"]])
        self.assertIn("d4", [m["san"] for m in rival["frequent_moves_by_ply"]["1"]])

    def test_ignores_games_without_shadowbot_or_result(self):
        pgn = """[White "Alpha"]
[Black "Beta"]
[Result "1-0"]

1. e4 e5 1-0
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "games.pgn"
            path.write_text(pgn, encoding="utf-8")
            report = analyse([path])
        self.assertEqual(report["games_analysed"], 0)
        self.assertEqual(report["opponents"], {})


if __name__ == "__main__":
    unittest.main()
