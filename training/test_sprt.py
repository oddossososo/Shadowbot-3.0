import unittest
from sprt import sprt


class SprtTests(unittest.TestCase):
    def test_invalid_empty_sample(self):
        with self.assertRaises(ValueError):
            sprt(0, 0, 0)

    def test_equal_results_are_inconclusive(self):
        llr, verdict = sprt(10, 20, 10)
        self.assertAlmostEqual(llr, 0.0, places=10)
        self.assertEqual(verdict, "CONTINUE")

    def test_strong_candidate_can_cross_upper_boundary(self):
        _, verdict = sprt(300, 200, 0)
        self.assertEqual(verdict, "ACCEPT_H1")

    def test_weak_candidate_can_cross_lower_boundary(self):
        _, verdict = sprt(0, 200, 300)
        self.assertEqual(verdict, "REJECT_H1")


if __name__ == "__main__":
    unittest.main()
