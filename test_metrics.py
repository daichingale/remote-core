import unittest

from metrics import summarize_delivery


class MetricsTest(unittest.TestCase):
    def test_unsorted_boundary_data(self):
        durations = list(range(20, 0, -1))
        self.assertEqual(summarize_delivery(durations), (10.5, 19))
        self.assertEqual(durations[0], 20)

    def test_empty_singleton_and_invalid(self):
        self.assertIsNone(summarize_delivery([]))
        self.assertEqual(summarize_delivery([3.2]), (3.2, 3.2))
        for value in (-1, float('inf'), float('nan')):
            with self.assertRaises(ValueError):
                summarize_delivery([value])
