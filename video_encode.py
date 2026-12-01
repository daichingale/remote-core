from fractions import Fraction
from PIL import Image
import av


class VideoEncoder:
    def __init__(self, width: int, height: int, fps: int, bitrate: int):
        if not (2 <= width <= 1600 and width % 2 == 0):
            raise ValueError(f"Width must be even and between 2 and 1600 inclusive, got {width}")
        if not (2 <= height <= 1600 and height % 2 == 0):
            raise ValueError(f"Height must be even and between 2 and 1600 inclusive, got {height}")
        if not (1 <= fps <= 60):
            raise ValueError(f"FPS must be between 1 and 60 inclusive, got {fps}")
        if not (64000 <= bitrate <= 8000000):
            raise ValueError(f"Bitrate must be between 64,000 and 8,000,000 inclusive, got {bitrate}")

        self.next_pts = 0
        c = av.CodecContext.create("libx264", "w")
        c.width = width
        c.height = height
        c.pix_fmt = "yuv420p"
        c.time_base = Fraction(1, fps)
        c.framerate = Fraction(fps, 1)
        c.bit_rate = bitrate
        c.gop_size = fps
        c.max_b_frames = 0
        c.options = {
            "preset": "ultrafast",
            "tune": "zerolatency",
            "x264-params": "repeat-headers=1:annexb=1:scenecut=0"
        }
        c.open()
        self.codec = c

    def encode(self, image: Image.Image) -> bytes:
        if image.size != (self.codec.width, self.codec.height):
            raise ValueError(f"Image size must be ({self.codec.width}, {self.codec.height}), got {image.size}")

        frame = av.VideoFrame.from_image(image.convert("RGB")).reformat(format="yuv420p")
        frame.pts = self.next_pts
        frame.time_base = self.codec.time_base

        packets = self.codec.encode(frame)

        if len(packets) == 0:
            raise RuntimeError("No packets returned from encoder")
        if len(packets) > 1:
            raise RuntimeError(f"Multiple packets returned from encoder: {len(packets)}")

        self.next_pts += 1
        return bytes(packets[0])
