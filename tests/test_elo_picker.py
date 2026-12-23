import unittest
from elo_picker import parse_elo_command, default_elo_for_opponent

class EloPickerTests(unittest.TestCase):
    def test_numeric_command_and_clamping(self):
        self.assertEqual(parse_elo_command("!elo 100", 0), ("number", 100))
        self.assertEqual(parse_elo_command("!elo 400", 0), ("number", 400))
        self.assertEqual(parse_elo_command("!elo 9999", 3), ("number", 3000))
        self.assertEqual(parse_elo_command("!elo -50", 2), ("number", 100))

    def test_numeric_only_first_four_plies(self):
        self.assertEqual(parse_elo_command("!elo 1500", 4), ("expired", None))

    def test_full_power_any_time(self):
        self.assertEqual(parse_elo_command("!elo max", 99), ("max", None))
        self.assertEqual(parse_elo_command("!elo full", 99), ("max", None))

    def test_ignore_invalid_commands(self):
        self.assertEqual(parse_elo_command("!elo nope", 0), (None, None))
        self.assertEqual(parse_elo_command("!coin", 0), (None, None))
        self.assertEqual(parse_elo_command("!elo 1200 extra", 0), ("help", None))
        self.assertEqual(parse_elo_command("!elo", 0), ("help", None))

    def test_time_control_rating_plus_50(self):
        self.assertEqual(default_elo_for_opponent({"blitzRating": 1842}, "blitz"), 1892)
        self.assertEqual(default_elo_for_opponent({"bulletRating": 390}, "bullet"), 440)
        self.assertEqual(default_elo_for_opponent({"rapidRating": 2990}, "rapid"), 3000)

if __name__ == "__main__":
    unittest.main()
