from importlib.util import find_spec
from io import BytesIO
import queue
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

from desk_preview import create_tls, frames, receive_exact, serve
from video_stream import VideoDecoder, VideoTrack, VIDEO_HEADER, video_size


class Stream(BytesIO):
    recv = BytesIO.read


@unittest.skipUnless(find_spec('av'), 'Optional PyAV package is not installed')
class VideoStreamTest(unittest.TestCase):
    def test_resolution_change_restarts_with_keyframe(self):
        picture = Image.new('RGB', (801, 451), 'orange')
        self.assertEqual(video_size(picture.size, 640), (640, 360))
        track = VideoTrack()
        decoder = VideoDecoder()
        for limit, fps, expected in ((640, 8, 1), (640, 8, 0), (960, 12, 1)):
            encoded = track.encode(picture, (limit, 60, fps))
            self.assertEqual(VIDEO_HEADER.unpack_from(encoded)[0], expected)
            image, _ = decoder.read(Stream(encoded), receive_exact)
            self.assertEqual(image.size, video_size(picture.size, limit))
        with self.assertRaises(ValueError):
            VideoDecoder().read(Stream(VIDEO_HEADER.pack(0, 3) + b'bad'), receive_exact)
        with self.assertRaises(ValueError):
            decoder.read(Stream(VIDEO_HEADER.pack(2, 3) + b'bad'), receive_exact)

    def test_h264_is_delivered_over_the_pinned_connection(self):
        self.check_connection(True)

    def test_jpeg_is_used_when_the_peer_has_no_decoder(self):
        with patch('desk_preview.VideoDecoder', side_effect=ImportError):
            self.check_connection(False)

    def check_connection(self, supports_video):
        listening = queue.Queue()
        stop = threading.Event()
        ticket = b'0123456789abcdef0123456789abcdef'
        failures = []
        with tempfile.TemporaryDirectory() as path:
            context, fingerprint = create_tls(path)

            def host():
                try:
                    serve('127.0.0.1', 0, ticket, context, stop, lambda _: None,
                          lambda: Image.new('RGB', (320, 200), (20, 80, 160)),
                          ready=listening.put, video=True)
                except Exception as exc:
                    failures.append(exc)

            worker = threading.Thread(target=host)
            worker.start()
            try:
                port = listening.get(timeout=3)
                stream = frames('127.0.0.1', port, ticket, fingerprint, stop)
                try:
                    for _ in range(3 if supports_video else 1):
                        image, bytes_received = next(stream)
                        self.assertEqual(image.size, (320, 200))
                        self.assertGreater(bytes_received, 0)
                        self.assertLess(abs(image.getpixel((10, 10))[2] - 160), 8)
                    stop.set()
                    self.assertIsNone(next(stream, None))
                finally:
                    stream.close()
            finally:
                stop.set()
                worker.join(3)
            self.assertEqual(failures, [])
            self.assertFalse(worker.is_alive())
