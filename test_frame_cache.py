import unittest

from PIL import Image

from frame_cache import FrameCache


class FrameCacheTest(unittest.TestCase):
    def test_only_reuses_exact_pixels_at_same_preset_and_profile(self):
        calls = []

        def encode(frame, preset, lossless):
            calls.append((frame.getpixel((0, 0)), preset, lossless))
            return len(calls)

        cache = FrameCache(encode)
        preset = (960, 60, 12)
        frame = Image.new('RGB', (2, 2))
        self.assertEqual(cache.frame(frame, preset), 1)
        self.assertEqual(cache.frame(frame.copy(), preset), 1)
        frame.putpixel((0, 0), (1, 2, 3))
        self.assertEqual(cache.frame(frame, preset), 2)
        self.assertEqual(cache.frame(frame, preset, lossless=True), 3)
        self.assertEqual(cache.frame(frame, (1280, 72, 16), lossless=True), 4)
