"""Compare traffic and encoder time for a moving synthetic desktop region."""

from statistics import median
from time import perf_counter_ns

from PIL import Image, ImageDraw

from desk_preview import FRAME, encode_image
from video_stream import VideoDecoder, VideoTrack


def make_frames():
    background = Image.effect_noise((960, 540), 10).convert('RGB')
    draw = ImageDraw.Draw(background)
    draw.rectangle((0, 0, 960, 45), fill='#204062')
    for row in range(70, 510, 21):
        draw.text((270, row), f'Remote Core benchmark content row {row}', fill='black')
    frames = []
    for offset in range(0, 240, 4):
        frame = background.copy()
        panel = ImageDraw.Draw(frame)
        panel.rectangle((50, 80 + offset, 205, 210 + offset), fill='#cb532a')
        panel.text((60, 90 + offset), 'moving panel', fill='white')
        frames.append(frame)
    return frames


def measure(images, encode):
    times = []
    lengths = 0
    for image in images:
        start = perf_counter_ns()
        payload = encode(image)
        times.append((perf_counter_ns() - start) / 1_000_000)
        lengths += len(payload) + FRAME.size
    return lengths, median(times)


def main():
    VideoDecoder()
    preset = (960, 60, 12)
    images = make_frames()
    track = VideoTrack()
    jpeg, jpeg_time = measure(images, lambda picture: encode_image(picture, preset))
    video, video_time = measure(images, lambda picture: track.encode(picture, preset))
    print(f'{len(images)} synthetic moving frames, same 960x540 source, header included, TLS excluded')
    print(f'JPEG: {jpeg:,} bytes; p50 encode {jpeg_time:.2f} ms')
    print(f'H.264: {video:,} bytes; p50 encode {video_time:.2f} ms')
    print(f'Transfer reduction: {(1 - video / jpeg) * 100:.1f}%')


if __name__ == '__main__':
    main()
