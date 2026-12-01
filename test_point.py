import unittest

from point import map_point


class PointTest(unittest.TestCase):
    def test_bounds_and_letterboxing(self):
        self.assertEqual(map_point(10, 20, 10, 20, 4, 4), (0, 0))
        self.assertEqual(map_point(13, 23, 10, 20, 4, 4), (65535, 65535))
        self.assertEqual(map_point(11, 22, 10, 20, 4, 4), (21845, 43690))
        for point in ((9, 20), (10, 19), (14, 20), (10, 24)):
            self.assertIsNone(map_point(*point, 10, 20, 4, 4))
        self.assertIsNone(map_point(0, 0, 0, 0, 1, 4))
