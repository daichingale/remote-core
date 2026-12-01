import math


PRESETS = ((640, 45, 8), (960, 60, 12), (1280, 72, 16), (1600, 82, 20))


class AdaptiveQuality:
    def __init__(self):
        self._index = 1
        self._slow_count = 0
        self._fast_count = 0

    @property
    def preset(self):
        return PRESETS[self._index]

    def observe(self, elapsed_seconds: float) -> tuple[int, int, int]:
        if not (math.isfinite(elapsed_seconds) and elapsed_seconds >= 0):
            raise ValueError("Invalid duration")

        current_fps = self.preset[2]
        deadline = 1.0 / current_fps
        half_deadline = deadline / 2

        if elapsed_seconds > deadline:
            self._slow_count += 1
            self._fast_count = 0
            if self._slow_count >= 3:
                self._index = max(0, self._index - 1)
                self._slow_count = 0
                self._fast_count = 0
        elif elapsed_seconds < half_deadline:
            self._fast_count += 1
            self._slow_count = 0
            if self._fast_count >= 12:
                self._index = min(len(PRESETS) - 1, self._index + 1)
                self._fast_count = 0
                self._slow_count = 0
        else:
            self._slow_count = 0
            self._fast_count = 0

        return self.preset
