import unittest
from elo_picker import parse_elo_command
from fair_play import (RATED_ELO_REPLY, elo_settings_for_game, elo_request_policy,
                       rated_mode_allowed, challenge_is_allowed, run_engine_with_recovery)


class FairPlayTests(unittest.TestCase):
    def test_rated_game_rejects_elo_400_and_stays_uncapped(self):
        command, value = parse_elo_command("!elo 400", 0)
        self.assertEqual((command, value), ("number", 400))
        self.assertEqual(elo_request_policy(True, command, value),
                         ("reject", False, 3000, RATED_ELO_REPLY))
        self.assertEqual(elo_settings_for_game(True, 400), (False, 3000))

    def test_casual_game_accepts_elo_100_and_3000(self):
        command, value = parse_elo_command("!elo 100", 0)
        self.assertEqual(elo_request_policy(False, command, value),
                         ("accept", True, 100, None))
        command, value = parse_elo_command("!elo 3000", 0)
        self.assertEqual(elo_request_policy(False, command, value),
                         ("accept", True, 3000, None))
        self.assertEqual(elo_settings_for_game(False, 3000), (False, 3000))


    def test_casual_only_challenge_filter(self):
        casual = {"rated": False, "variant": {"key": "standard"}, "timeControl": {"limit": 300}}
        rated = {"rated": True, "variant": {"key": "standard"}, "timeControl": {"limit": 300}}
        self.assertTrue(challenge_is_allowed(casual, allow_rated=False))
        self.assertFalse(challenge_is_allowed(rated, allow_rated=False))
        self.assertTrue(challenge_is_allowed(rated, allow_rated=True))
        self.assertFalse(rated_mode_allowed("false"))
        self.assertFalse(rated_mode_allowed("False"))
        self.assertTrue(rated_mode_allowed("true"))

    def test_engine_crash_recovery_and_legal_fallback(self):
        import chess
        board = chess.Board()
        calls = {"search": 0, "reset": 0, "fallback": 0}
        def search():
            calls["search"] += 1
            if calls["search"] == 1:
                raise RuntimeError("simulated engine crash")
            return chess.Move.from_uci("e2e4")
        def reset():
            calls["reset"] += 1
        def fallback():
            calls["fallback"] += 1
            return chess.Move.from_uci("d2d4")
        move = run_engine_with_recovery(board, search, reset, fallback)
        self.assertEqual(move, chess.Move.from_uci("e2e4"))
        self.assertEqual(calls, {"search": 2, "reset": 1, "fallback": 0})

    def test_engine_double_failure_uses_legal_fallback(self):
        import chess
        board = chess.Board()
        calls = {"reset": 0}
        def search():
            raise TimeoutError("simulated search timeout")
        def reset():
            calls["reset"] += 1
        fallback = lambda: chess.Move.from_uci("d2d4")
        move = run_engine_with_recovery(board, search, reset, fallback)
        self.assertEqual(move, fallback())
        self.assertIn(move, board.legal_moves)
        self.assertEqual(calls["reset"], 2)

if __name__ == "__main__":
    unittest.main()
