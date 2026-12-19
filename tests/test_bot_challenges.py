"""Tests for Shadowbot's Lichess challenge policy."""
import os
import unittest

# bot.py validates configuration at import time; tests need no real credential
# because none of these cases make an HTTP request.
os.environ.setdefault("LICHESS_TOKEN", "unit-test-token")

import bot


class ChallengePolicyTests(unittest.TestCase):
    def test_outgoing_challenges_are_always_rated(self):
        payload = bot.challenge_request_data()
        self.assertEqual(payload["rated"], "true")
        self.assertEqual(payload["variant"], "standard")
        self.assertEqual(payload["color"], "random")

    def test_accepts_rated_standard_challenge(self):
        challenge = {
            "rated": True,
            "variant": {"key": "standard"},
            "timeControl": {"limit": 600, "increment": 5},
        }
        self.assertTrue(bot.should_accept_challenge(challenge))

    def test_accepts_casual_standard_challenge(self):
        challenge = {
            "rated": False,
            "variant": {"key": "standard"},
            "timeControl": {"limit": 60, "increment": 0},
        }
        self.assertTrue(bot.should_accept_challenge(challenge))

    def test_rejects_nonstandard_variant(self):
        challenge = {
            "rated": True,
            "variant": {"key": "chess960"},
            "timeControl": {"limit": 600, "increment": 5},
        }
        self.assertFalse(bot.should_accept_challenge(challenge))

    def test_rejects_short_or_correspondence_clock(self):
        for limit in (0, 30, None):
            with self.subTest(limit=limit):
                challenge = {
                    "variant": {"key": "standard"},
                    "timeControl": {"limit": limit},
                }
                self.assertFalse(bot.should_accept_challenge(challenge))

    def test_rejects_malformed_challenge(self):
        self.assertFalse(bot.should_accept_challenge(None))
        self.assertFalse(bot.should_accept_challenge({"variant": "standard"}))


if __name__ == "__main__":
    unittest.main()
