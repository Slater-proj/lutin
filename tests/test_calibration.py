import unittest

import context  # noqa: F401
from lutin import calibration

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


class Choice(unittest.TestCase):
    def test_candidates_by_available_cores(self):
        self.assertEqual(calibration.candidates(6), [2, 3, 4, 6])
        self.assertEqual(calibration.candidates(18), [6, 9, 12, 18])
        self.assertEqual(calibration.candidates(2), [2], "deux cœurs : rien à comparer")
        self.assertEqual(calibration.candidates(0, cpus=8), [3, 4, 5, 8])

    def test_smallest_core_count_within_3_percent_of_best(self):
        measures = [
            {"fils": 4, "tok_s": 9.0},
            {"fils": 6, "tok_s": 10.2},
            {"fils": 8, "tok_s": 10.3},
            {"fils": 12, "tok_s": 9.5},
        ]
        self.assertEqual(
            calibration.choose(measures), 6, "10,2 est à moins de 3 % de 10,3 : on garde des cœurs pour le reste"
        )
        self.assertEqual(
            calibration.choose([{"fils": 4, "tok_s": 8.0}, {"fils": 8, "tok_s": 12.0}]), 8, "un vrai gain est suivi"
        )
        self.assertEqual(
            calibration.choose([{"fils": 4, "tok_s": None}, {"fils": 8, "tok_s": 5.0}]),
            8,
            "une mesure manquée est ignorée",
        )

    def test_no_measure_no_advice(self):
        self.assertIsNone(calibration.choose([]))
        self.assertIsNone(calibration.choose([{"fils": 4, "tok_s": None}]))


if __name__ == "__main__":
    unittest.main()
