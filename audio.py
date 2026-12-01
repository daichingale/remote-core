"""Optional WASAPI speaker loopback and bounded PCM playback."""

from contextlib import ExitStack
from dataclasses import dataclass
from queue import Empty, Full, Queue
import struct

AUDIO_MARKER = 0xFFFFFFFE
PCM_HEADER = struct.Struct('!IBH')
MAX_PCM_BYTES = 32768


@dataclass(frozen=True)
class AudioPacket:
    rate: int
    channels: int
    data: bytes

    def encode(self):
        validate(self.rate, self.channels, len(self.data))
        return PCM_HEADER.pack(self.rate, self.channels, len(self.data)) + self.data

    @classmethod
    def read(cls, connection, receive):
        rate, channels, size = PCM_HEADER.unpack(receive(connection, PCM_HEADER.size))
        validate(rate, channels, size)
        return cls(rate, channels, receive(connection, size))


def validate(rate, channels, size):
    if (channels not in (1, 2) or not 16000 <= rate <= 192000
            or not 0 < size <= MAX_PCM_BYTES or size % (2 * channels)):
        raise ValueError('無効な音声形式です。')


def put_latest(queue, item):
    try:
        queue.put_nowait(item)
    except Full:
        try:
            queue.get_nowait()
        except Empty:
            pass
        queue.put_nowait(item)


def audio_library():
    try:
        import pyaudiowpatch
    except ImportError as exc:
        raise RuntimeError('音声機能には PyAudioWPatch が必要です。') from exc
    return pyaudiowpatch


class SpeakerCapture:
    def __init__(self):
        self.packets = Queue(maxsize=6)
        self.cleanup = ExitStack()

    def __enter__(self):
        pyaudio = audio_library()
        try:
            device = self.cleanup.enter_context(pyaudio.PyAudio())
            loopback = device.get_default_wasapi_loopback()
            self.rate = int(loopback['defaultSampleRate'])
            self.channels = min(2, int(loopback['maxInputChannels']))
            block = self.rate // 50
            validate(self.rate, self.channels, block * 2 * self.channels)

            def capture(data, _frames, _timings, _status):
                if data:
                    put_latest(self.packets, AudioPacket(self.rate, self.channels, data))
                return None, pyaudio.paContinue

            self.cleanup.enter_context(device.open(format=pyaudio.paInt16, channels=self.channels,
                                                   rate=self.rate, frames_per_buffer=block, input=True,
                                                   input_device_index=loopback['index'], stream_callback=capture))
        except BaseException:
            self.cleanup.close()
            raise
        return self

    def take(self):
        packets = []
        for _ in range(6):
            try:
                packets.append(self.packets.get_nowait())
            except Empty:
                break
        return packets

    def __exit__(self, *exc):
        return self.cleanup.__exit__(*exc)


class SpeakerPlayback:
    def __init__(self, packet):
        self.rate, self.channels = packet.rate, packet.channels
        self.pending = Queue(maxsize=6)
        self.cleanup = ExitStack()

    def __enter__(self):
        pyaudio = audio_library()
        buffered = bytearray()

        def play(_data, count, _timings, _status):
            length = count * self.channels * 2
            while len(buffered) < length:
                try:
                    buffered.extend(self.pending.get_nowait())
                except Empty:
                    break
            ready = bytes(buffered[:length])
            del buffered[:length]
            return ready.ljust(length, b'\x00'), pyaudio.paContinue

        try:
            device = self.cleanup.enter_context(pyaudio.PyAudio())
            self.cleanup.enter_context(device.open(format=pyaudio.paInt16, channels=self.channels,
                                                   rate=self.rate, frames_per_buffer=self.rate // 50,
                                                   output=True, stream_callback=play))
        except BaseException:
            self.cleanup.close()
            raise
        return self

    def put(self, packet):
        if (packet.rate, packet.channels) != (self.rate, self.channels):
            raise ValueError('共有中に音声形式が変更されました。')
        put_latest(self.pending, packet.data)

    def __exit__(self, *exc):
        return self.cleanup.__exit__(*exc)
