import unittest

from quality import AdaptiveQuality, PRESETS


class AdaptiveTest(unittest.TestCase):
    def test_hysteresis_and_clamps(self):
        quality = AdaptiveQuality()
        self.assertEqual(quality.preset, PRESETS[1])
        for _ in range(2):
            self.assertEqual(quality.observe(.2), PRESETS[1])
        self.assertEqual(quality.observe(.2), PRESETS[0])
        for _ in range(30):
            self.assertEqual(quality.observe(.2), PRESETS[0])
        for _ in range(11):
            self.assertEqual(quality.observe(.001), PRESETS[0])
        self.assertEqual(quality.observe(.001), PRESETS[1])
        for _ in range(80):
            quality.observe(.001)
        self.assertEqual(quality.preset, PRESETS[-1])

    def test_neutral_frames_clear_streak_invalid_frames_do_not(self):
        quality = AdaptiveQuality()
        quality.observe(.2)
        quality.observe(.06)
        quality.observe(.2)
        for invalid in (-1, float('inf'), float('nan')):
            with self.assertRaises(ValueError):
                quality.observe(invalid)
        self.assertEqual(quality.observe(.2), PRESETS[1])
        self.assertEqual(quality.observe(.2), PRESETS[0])

    def test_slow_frame_breaks_fast_streak(self):
        quality = AdaptiveQuality()
        for _ in range(11):
            quality.observe(.001)
        quality.observe(.2)
        for _ in range(11):
            self.assertEqual(quality.observe(.001), PRESETS[1])
        self.assertEqual(quality.observe(.001), PRESETS[2])
