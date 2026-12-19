import unittest
from unittest.mock import Mock, patch

import chess
import requests

import tablebase


class TablebaseTests(unittest.TestCase):
    def setUp(self):
        tablebase.clear_tablebase_cache()

    @patch("tablebase._SESSION.get")
    def test_winning_seven_piece_position_selects_fastest_win(self, get):
        board = chess.Board("8/8/8/8/8/2k5/2q2PP1/K1R4R w - - 99 1")
        # Seven pieces: K+2R+2P vs K+Q. Categories are opponent POV.
        self.assertEqual(len(board.piece_map()), 7)
        legal = list(board.legal_moves)
        self.assertGreaterEqual(len(legal), 3)
        get.return_value = Mock(
            raise_for_status=Mock(),
            json=Mock(return_value={"moves": [
                {"uci": legal[0].uci(), "category": "draw", "dtz": 0},
                {"uci": legal[1].uci(), "category": "loss", "dtz": 9},
                {"uci": legal[2].uci(), "category": "loss", "dtz": 3},
            ]}),
        )
        move = tablebase.get_online_tablebase_move(board, {"wtime": 10000})
        self.assertEqual(move, legal[2])
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["timeout"], 0.5)

    @patch("tablebase._SESSION.get")
    def test_avoids_cursed_win_for_opponent_near_50_move_rule(self, get):
        board = chess.Board("8/8/8/8/8/2k5/2q2PP1/K1R4R w - - 99 1")
        legal = list(board.legal_moves)
        self.assertTrue(legal)
        get.return_value = Mock(
            raise_for_status=Mock(),
            json=Mock(return_value={"moves": [
                {"uci": legal[0].uci(), "category": "cursed-win", "dtz": 1},
                {"uci": legal[-1].uci(), "category": "draw", "dtz": 12},
            ]}),
        )
        move = tablebase.get_online_tablebase_move(board, {"wtime": 10000})
        self.assertEqual(move, legal[-1])


    @patch("tablebase._SESSION.get")
    def test_prefers_blessed_loss_over_draw_for_cursed_win(self, get):
        # Halfmove clock 99 makes the 50-move-rule distinction especially
        # important. Categories are from the opponent's perspective:
        # blessed-loss means our side has a cursed win.
        board = chess.Board("8/8/8/8/8/2k5/2q2PP1/K1R4R w - - 99 1")
        legal = list(board.legal_moves)
        get.return_value = Mock(
            raise_for_status=Mock(),
            json=Mock(return_value={"moves": [
                {"uci": legal[0].uci(), "category": "draw", "dtz": 0},
                {"uci": legal[-1].uci(), "category": "blessed-loss", "dtz": 7},
            ]}),
        )
        move = tablebase.get_online_tablebase_move(board, {"wtime": 10000})
        self.assertEqual(move, legal[-1])

    @patch("tablebase._SESSION.get", side_effect=requests.Timeout("slow"))
    def test_timeout_falls_back_to_none(self, get):
        board = chess.Board("8/8/8/8/8/2k5/2q2PP1/K1R4R w - - 99 1")
        self.assertIsNone(tablebase.get_online_tablebase_move(board, {"wtime": 10000}))
        get.assert_called_once()

    @patch("tablebase._SESSION.get")
    def test_low_clock_skips_http(self, get):
        board = chess.Board("8/8/8/8/8/2k5/2q2PP1/K1R4R w - - 99 1")
        self.assertIsNone(tablebase.get_online_tablebase_move(board, {"wtime": 1499}))
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
