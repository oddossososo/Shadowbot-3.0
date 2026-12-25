import unittest
from sprt import sprt


class SprtTests(unittest.TestCase):
    def test_invalid_empty_sample(self):
        with self.assertRaises(ValueError):
            sprt(0, 0, 0)

    def test_equal_wins_and_losses_are_inconclusive(self):
        llr, verdict = sprt(10, 20, 10)
        self.assertAlmostEqual(llr, 0.0, places=12)
        self.assertEqual(verdict, "CONTINUE")

    def test_strong_candidate_crosses_upper_boundary(self):
        _, verdict = sprt(300, 200, 0)
        self.assertEqual(verdict, "ACCEPT_H1")

    def test_weak_candidate_crosses_lower_boundary(self):
        _, verdict = sprt(0, 200, 300)
        self.assertEqual(verdict, "REJECT_H1")

    def test_draw_rate_preserves_requested_overall_elo_score(self):
        # At +5 Elo, expected score remains logistic(+5), not +2 Elo.
        from sprt import score_probability
        expected = score_probability(5.0)
        wins, draws, losses = (0.60 * expected - 0.30), 0.60, (0.40 - 0.60 * expected)
        self.assertAlmostEqual(wins + draws / 2.0, expected)
        self.assertAlmostEqual(losses + draws / 2.0, 1.0 - expected)

    def test_rejects_infeasible_draw_rate(self):
        with self.assertRaises(ValueError):
            sprt(5, 5, 5, elo0=0, elo1=1000, draw_rate=0.60)


if __name__ == "__main__":
    unittest.main()
