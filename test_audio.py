from io import BytesIO
import unittest

from audio import AudioPacket, PCM_HEADER
from desk_preview import receive_exact


class Stream(BytesIO):
    recv = BytesIO.read


class AudioTest(unittest.TestCase):
    def test_pcm_round_trip_and_header_bounds(self):
        packet = AudioPacket(48000, 2, b'\x01\x00\xfe\xff' * 100)
        self.assertEqual(AudioPacket.read(Stream(packet.encode()), receive_exact), packet)
        for header in (PCM_HEADER.pack(0, 2, 4), PCM_HEADER.pack(48000, 6, 12),
                       PCM_HEADER.pack(48000, 2, 3), PCM_HEADER.pack(48000, 2, 65532)):
            stream = Stream(header)
            with self.assertRaises(ValueError):
                AudioPacket.read(stream, receive_exact)
            self.assertEqual(stream.tell(), PCM_HEADER.size)
