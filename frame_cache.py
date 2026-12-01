"""Skip repeated encoding of unchanged frames while bounding comparison work."""


class FrameCache:
    def __init__(self, encode):
        self.encode = encode
        self.key = None
        self.pixels = None
        self.payload = None
        self.misses = 0
        self.skip = 0

    def frame(self, image, preset, lossless=False):
        key = (image.mode, image.size, preset, lossless)
        if key != self.key:
            self.key = key
            self.pixels = self.payload = None
            self.misses = self.skip = 0
        if self.skip:
            self.skip -= 1
            return self.encode(image, preset, lossless)

        pixels = image.tobytes()
        if pixels == self.pixels:
            self.misses = 0
            return self.payload

        payload = self.encode(image, preset, lossless)
        self.pixels, self.payload = pixels, payload
        self.misses += 1
        if self.misses >= 4:
            self.skip = 8
            self.misses = 0
            self.pixels = self.payload = None
        return payload
