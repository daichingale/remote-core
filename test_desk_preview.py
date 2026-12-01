import queue
import io
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image

from audio import AudioPacket
from desk_preview import create_tls, encode_image, frames, lan_address, serve
from invitation import create_invitation, parse_pairing
from remote_input import InputBuffer, KEY_DOWN, LEFT_DOWN, MOVE
from test_remote_input import Recorder


class DeskPreviewTest(unittest.TestCase):
    def test_allowed_addresses(self):
        self.assertEqual(lan_address('192.168.10.20'), '192.168.10.20')
        self.assertEqual(lan_address('127.0.0.1'), '127.0.0.1')
        for address in ('0.0.0.0', '8.8.8.8', 'example.com', '::1'):
            with self.assertRaises(ValueError):
                lan_address(address)

    def test_pinning_ticket_frames_and_stop(self):
        self.check_session(False)

    def test_optional_click_runs_only_when_granted(self):
        self.check_session(True)

    def test_control_session_releases_inputs_on_disconnect(self):
        self.check_session(True, full_control=True)

    def test_file_transfer_requires_a_save_destination(self):
        self.check_session(False, send_document=True)

    def test_pcm_is_delivered_through_the_encrypted_session(self):
        self.check_session(False, send_audio=True)

    def test_resume_rotates_secret_and_rejects_original_pairing_code(self):
        listening = queue.Queue()
        stopped = threading.Event()
        initial = b'0123456789abcdef0123456789abcdef'
        tokens = []
        failures = []
        with tempfile.TemporaryDirectory() as directory:
            context, fingerprint = create_tls(directory)

            def worker():
                try:
                    serve('127.0.0.1', 0, initial, context, stopped, lambda _: None,
                          lambda: Image.new('RGB', (32, 32)), ready=listening.put, resume_window=3)
                except Exception as exc:
                    failures.append(exc)

            server = threading.Thread(target=worker)
            server.start()
            try:
                port = listening.get(timeout=3)

                def connect(credential):
                    return frames('127.0.0.1', port, credential, fingerprint, stopped, resume_ticket=tokens.append)

                session = connect(initial)
                next(session)
                session.close()  # simulates losing the transport without requesting disconnect
                with self.assertRaises(ValueError):
                    next(connect(initial))
                resumed = connect(tokens[0])
                next(resumed)
                self.assertEqual(len(tokens), 2)
                self.assertNotEqual(tokens[0], tokens[1])
                stopped.set()
                self.assertIsNone(next(resumed, None))
                resumed.close()
            finally:
                stopped.set()
                server.join(4)
            self.assertFalse(server.is_alive())
            self.assertEqual(failures, [])

    def test_png_profile_preserves_pixels(self):
        original = Image.new('RGB', (2, 2), (129, 17, 203))
        original.putpixel((1, 1), (16, 128, 219))
        encoded = encode_image(original, (640, 45, 8), lossless=True)
        with Image.open(io.BytesIO(encoded)) as decoded:
            self.assertEqual(decoded.format, 'PNG')
            self.assertEqual(decoded.tobytes(), original.tobytes())

    def check_session(self, allow_click, full_control=False, send_document=False, send_audio=False):
        address = '127.0.0.1'
        listening = queue.Queue()
        ticket = b'1234567890abcdef1234567890abcdef'
        stop = threading.Event()
        peer_events = []
        server_errors = []
        delivered_clicks = []
        connection_modes = []
        recorder = Recorder()
        offers = queue.Queue()
        uploads = queue.Queue()
        offered = []
        transfers = []
        audio_packets = []
        expected_audio = AudioPacket(48000, 2, b'\x10\xff\x18\x00' * 200)

        class Capture:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def take(self):
                return [expected_audio]

        class Playback(Capture):
            def put(self, packet):
                audio_packets.append(packet)
        started = threading.Event()
        captures = 0

        def capture():
            nonlocal captures
            captures += 1
            started.set()
            # A static second capture must not yield a second image to the viewer.
            blue = (160, 160, 120, 80)[min(captures - 1, 3)]
            return Image.new('RGB', (320, 200), (20, 80, blue))

        with tempfile.TemporaryDirectory() as directory:
            context, fingerprint = create_tls(directory)
            source = Path(directory) / '資料.txt'
            rejected = Path(directory) / 'declined.txt'
            target = Path(directory) / 'saved.txt'
            upload_source = Path(directory) / 'viewer.txt'
            upload_target = Path(directory) / 'received-at-host.txt'
            contents = 'ローカル転送のテスト\n'.encode() * 8000
            if send_document:
                rejected.write_bytes(b'no')
                source.write_bytes(contents)
                offers.put(rejected)
                offers.put(source)
                upload_source.write_bytes(b'viewer upload')
                uploads.put(upload_source)

            def accept(name, size):
                offered.append((name, size))
                return target if name == source.name else None

            def worker():
                try:
                    serve(address, 0, ticket, context, stop, peer_events.append, capture,
                          click=None if full_control else lambda x, y: delivered_clicks.append((x, y)),
                          allow_same_host=allow_click or send_audio, input_factory=(lambda: recorder) if full_control else None,
                          lossless=full_control, offers=offers, report_file=transfers.append,
                          ready=lambda port: listening.put(create_invitation(address, port, ticket.decode('ascii'), fingerprint)),
                          file_offer=(lambda _name, _size: upload_target) if send_document else None,
                          audio_factory=Capture if send_audio else None)
                except Exception as exc:
                    server_errors.append(exc)

            thread = threading.Thread(target=worker)
            thread.start()
            try:
                pairing = parse_pairing(listening.get(timeout=3), '192.168.1.25', 1024)
                with self.assertRaisesRegex(ValueError, '指紋'):
                    next(frames(pairing.address, pairing.port, pairing.ticket, '0' * 64, stop))
                with self.assertRaisesRegex(ValueError, '共有コード'):
                    next(frames(pairing.address, pairing.port, b'0' * len(ticket), pairing.fingerprint, stop))
                self.assertFalse(started.is_set())

                clicks = queue.Queue()
                clicks.put((12345, 45678))
                controls = InputBuffer()
                controls.add(LEFT_DOWN, 100, 200)
                controls.add(MOVE, 300, 400)
                controls.add(KEY_DOWN, ord('A'))
                stream = frames(pairing.address, pairing.port, pairing.ticket, pairing.fingerprint, stop, clicks,
                                connection_modes.append, controls, accept if send_document else None,
                                offers=uploads if send_document else None,
                                playback_factory=(lambda _packet: Playback()) if send_audio else None)
                try:
                    for blue in (160, 120, 80):
                        image, encoded_bytes = next(stream)
                        self.assertEqual(image.size, (320, 200))
                        self.assertGreater(encoded_bytes, 0)
                        self.assertLess(abs(image.getpixel((0, 0))[2] - blue), 5)
                    stop.set()
                    with self.assertRaises(StopIteration):
                        next(stream)
                finally:
                    stream.close()
            finally:
                stop.set()
                thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertEqual(server_errors, [])
            self.assertGreaterEqual(captures, 4)
            self.assertEqual(len(peer_events), 1)
            self.assertEqual(connection_modes, [allow_click or send_audio])
            self.assertEqual(delivered_clicks, [(12345, 45678)] if (allow_click or send_audio) and not full_control else [])
            expected = [('move', 100, 200), ('button', 'left', True), ('move', 300, 400),
                        ('key', ord('A'), True), ('key', ord('A'), False), ('button', 'left', False)]
            self.assertEqual(recorder.events, expected if full_control else [])
            if send_audio:
                self.assertGreaterEqual(len(audio_packets), 3)
                self.assertTrue(all(packet == expected_audio for packet in audio_packets))
            if send_document:
                self.assertEqual(offered, [(rejected.name, 2), (source.name, len(contents))])
                self.assertEqual(target.read_bytes(), contents)
                self.assertEqual(upload_target.read_bytes(), b'viewer upload')
                self.assertCountEqual(transfers, ['ファイルが受け取られませんでした', 'ファイル送信完了', 'ファイルを保存しました'])
                self.assertEqual(list(Path(directory).glob('.remote-core-*')), [])


if __name__ == '__main__':
    unittest.main()
