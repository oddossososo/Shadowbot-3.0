import unittest
from fair_play import RATED_ELO_REPLY, elo_settings_for_game


class FairPlayTests(unittest.TestCase):
    def test_rated_game_rejects_elo_400_and_stays_uncapped(self):
        self.assertEqual(elo_settings_for_game(True, 400), (False, 3000))
        self.assertIn("Rated games always run at full power", RATED_ELO_REPLY)

    def test_casual_game_accepts_elo_boundary_values(self):
        self.assertEqual(elo_settings_for_game(False, 100), (True, 100))
        self.assertEqual(elo_settings_for_game(False, 3000), (False, 3000))


if __name__ == "__main__":
    unittest.main()
