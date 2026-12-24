import unittest
from elo_picker import parse_elo_command
from fair_play import RATED_ELO_REPLY, elo_settings_for_game, elo_request_policy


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


if __name__ == "__main__":
    unittest.main()
