import unittest
from fractions import Fraction
from importlib.util import find_spec

from PIL import Image, ImageDraw

if find_spec('av'):
    import av
    from video_encode import VideoEncoder


@unittest.skipUnless(find_spec('av'), 'Optional PyAV package is not installed')
class EncoderTest(unittest.TestCase):
    def test_successive_frames_use_transport_timestamps(self):
        timestamps = []

        class Recorder:
            width, height = 160, 100
            time_base = Fraction(1, 12)

            def encode(self, frame):
                timestamps.append((frame.pts, frame.time_base))
                return [b'frame']

        encoder = VideoEncoder(160, 100, 12, 250_000)
        encoder.codec = Recorder()
        image = Image.new('RGB', (160, 100))
        for _ in range(3):
            encoder.encode(image)
        self.assertEqual(timestamps, [(0, Fraction(1, 12)), (1, Fraction(1, 12)), (2, Fraction(1, 12))])
    def test_outputs_immediately_and_decodes_motion(self):
        encoder = VideoEncoder(160, 100, 12, 250_000)
        decoder = av.CodecContext.create('h264', 'r')
        sizes = []
        for i in range(15):
            image = Image.new('RGB', (160, 100), (25, 55, 120))
            ImageDraw.Draw(image).rectangle((i * 4, 0, i * 4 + 22, 30), fill=(200, 20, 30))
            packet = encoder.encode(image)
            frames = decoder.decode(av.Packet(packet))
            self.assertEqual(len(frames), 1)
            self.assertEqual((frames[0].width, frames[0].height), image.size)
            self.assertEqual(bool(frames[0].key_frame), i in (0, 12))
            self.assertGreater(frames[0].to_image().getpixel((i * 4 + 10, 15))[0], 170)
            sizes.append(len(packet))
        self.assertLess(sum(sizes[1:12]) / 11, sizes[0])

    def test_rejects_odd_and_oversized_input(self):
        for args in ((161, 100, 12, 250_000), (160, 1602, 12, 250_000), (160, 100, 0, 250_000),
                     (160, 100, 12, 1)):
            with self.assertRaises(ValueError):
                VideoEncoder(*args)
        with self.assertRaises(ValueError):
            VideoEncoder(160, 100, 12, 250_000).encode(Image.new('RGB', (162, 100)))
