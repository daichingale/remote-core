"""Compare encoding with and without the unchanged-frame cache on synthetic input."""

import argparse
import statistics
import time

from PIL import Image

from desk_preview import encode_image
from frame_cache import FrameCache
from metrics import summarize_delivery


def timed(call, count):
    values = []
    for _ in range(count):
        start = time.perf_counter_ns()
        call()
        values.append((time.perf_counter_ns() - start) / 1_000_000)
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iterations', type=int, default=30)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error('--iterations must be positive')
    frame = Image.effect_noise((1920, 1080), 24).convert('RGB')
    preset = (1600, 82, 20)
    print('Synthetic static 1920x1080 source, 1600-pixel frame cap. Encoding and cache time only.')
    for lossless in (False, True):
        cache = FrameCache(encode_image)
        cache.frame(frame, preset, lossless)
        before = timed(lambda: encode_image(frame, preset, lossless), args.iterations)
        after = timed(lambda: cache.frame(frame, preset, lossless), args.iterations)
        original = summarize_delivery(before)
        reused = summarize_delivery(after)
        percent = (1 - statistics.mean(after) / statistics.mean(before)) * 100
        name = 'PNG' if lossless else 'JPEG'
        print(f'{name}: p50/p95 {original[0]:.1f}/{original[1]:.1f} ms -> '
              f'{reused[0]:.1f}/{reused[1]:.1f} ms ({percent:.1f}% less time on average).')


if __name__ == '__main__':
    main()
