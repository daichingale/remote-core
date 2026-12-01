import unittest

from displays import Display, capture_display, map_virtual_point, virtual_bounds


class DisplaysTest(unittest.TestCase):
    def test_negative_origin_and_secondary_coordinates(self):
        left = Display('left', (-1280, -100, 0, 924), False)
        main = Display('main', (0, 0, 1920, 1080), True)
        desktop = virtual_bounds([left, main])
        self.assertEqual(desktop, (-1280, -100, 1920, 1080))
        self.assertEqual(map_virtual_point(0, 0, left.bounds, desktop), (0, 0))
        self.assertEqual(map_virtual_point(65535, 65535, main.bounds, desktop), (65535, 65535))
        self.assertEqual(map_virtual_point(0, 0, main.bounds, desktop), (26222, 5558))

    def test_capture_stops_on_display_change(self):
        display = Display('main', (0, 0, 1920, 1080), True)
        grabbed = []
        capture_display(display, display.bounds, lambda: [display], lambda **kwargs: grabbed.append(kwargs))
        changed = Display('main', (0, 0, 1280, 720), True)
        with self.assertRaises(ValueError):
            capture_display(display, display.bounds, lambda: [changed], lambda **kwargs: grabbed.append(kwargs))
        self.assertEqual(grabbed, [{'bbox': display.bounds, 'all_screens': True}])
