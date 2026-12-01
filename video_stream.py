"""Bounded video access units within a Remote Core session."""

import struct

from PIL import Image

VIDEO_MARKER = 0xFFFFFFFD
VIDEO_OFFER = 0xFFFFFFFC
VIDEO_HEADER = struct.Struct('!BI')
MAX_VIDEO_PACKET = 2 * 1024 * 1024
MAX_EDGE = 1600
BITRATES = {8: 800_000, 12: 1_600_000, 16: 2_500_000, 20: 4_000_000}


def video_size(size, limit):
    w, h = size
    scale = min(1, limit / max(w, h))
    return max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)


class VideoTrack:
    def __init__(self):
        from video_encode import VideoEncoder

        self.create_encoder = VideoEncoder
        self.encoder = None
        self.settings = None

    def encode(self, image, preset):
        limit, _quality, fps = preset
        size = video_size(image.size, limit)
        settings = (*size, fps, BITRATES[fps])
        reset = settings != self.settings
        if reset:
            self.encoder = self.create_encoder(*settings)
            self.settings = settings
        if image.size != size:
            image = image.resize(size, Image.Resampling.BILINEAR)
        packet = self.encoder.encode(image)
        if not 0 < len(packet) <= MAX_VIDEO_PACKET:
            raise ValueError('動画フレームが上限を超えました。')
        return VIDEO_HEADER.pack(reset, len(packet)) + packet


class VideoDecoder:
    def __init__(self):
        import av

        self.av = av
        self.codec = None

    def read(self, connection, receive):
        reset, length = VIDEO_HEADER.unpack(receive(connection, VIDEO_HEADER.size))
        if reset not in (0, 1) or not 0 < length <= MAX_VIDEO_PACKET or (self.codec is None and not reset):
            raise ValueError('動画フレームの情報が不正です。')
        if reset:
            self.codec = self.av.CodecContext.create('h264', 'r')
            self.codec.options = {'max_pixels': '3000000', 'threads': '1'}
            self.codec.open()
            if self.codec.options:
                raise RuntimeError('動画デコーダーの上限を設定できませんでした。')
        payload = receive(connection, length)
        try:
            frames = self.codec.decode(self.av.Packet(payload))
        except self.av.error.FFmpegError as exc:
            raise ValueError('動画フレームをデコードできませんでした。') from exc
        if len(frames) != 1:
            raise ValueError('無効な動画フレームです。')
        frame = frames[0]
        if ((reset and not frame.key_frame) or not 0 < frame.width <= MAX_EDGE or not 0 < frame.height <= MAX_EDGE):
            raise ValueError('無効な動画サイズです。')
        return frame.to_image(), length
