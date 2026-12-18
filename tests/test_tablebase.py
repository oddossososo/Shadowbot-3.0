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
        board = chess.Board("8/8/8/8/8/2k5/2q5/K1R4R w - - 0 1")
        # Seven pieces: K+2R vs K+Q. The API categories are opponent POV.
        self.assertEqual(sum(p.symbol().isalpha() for p in board.piece_map().values()), 5)
        get.return_value = Mock(
            raise_for_status=Mock(),
            json=Mock(return_value={"moves": [
                {"uci": "a1b1", "category": "draw", "dtz": 0},
                {"uci": "c1c2", "category": "loss", "dtz": 9},
                {"uci": "h1h8", "category": "loss", "dtz": 3},
            ]}),
        )
        move = tablebase.get_online_tablebase_move(board, {"wtime": 10000})
        self.assertEqual(move, chess.Move.from_uci("h1h8"))
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["timeout"], 0.15)

    @patch("tablebase._SESSION.get")
    def test_cursed_win_is_ranked_below_draw(self, get):
        board = chess.Board("8/8/8/8/8/2k5/2q5/K1R4R w - - 0 1")
        legal = list(board.legal_moves)
        self.assertTrue(legal)
        get.return_value = Mock(
            raise_for_status=Mock(),
            json=Mock(return_value={"moves": [
                {"uci": legal[0].uci(), "category": "blessed-loss", "dtz": 1},
                {"uci": legal[-1].uci(), "category": "draw", "dtz": 12},
            ]}),
        )
        move = tablebase.get_online_tablebase_move(board, {"wtime": 10000})
        self.assertEqual(move, legal[-1])

    @patch("tablebase._SESSION.get", side_effect=requests.Timeout("slow"))
    def test_timeout_falls_back_to_none(self, get):
        board = chess.Board("8/8/8/8/8/2k5/2q5/K1R4R w - - 0 1")
        self.assertIsNone(tablebase.get_online_tablebase_move(board, {"wtime": 10000}))
        get.assert_called_once()

    @patch("tablebase._SESSION.get")
    def test_low_clock_skips_http(self, get):
        board = chess.Board("8/8/8/8/8/2k5/2q5/K1R4R w - - 0 1")
        self.assertIsNone(tablebase.get_online_tablebase_move(board, {"wtime": 1499}))
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
