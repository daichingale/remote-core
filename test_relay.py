import secrets
import tempfile
import threading
import time
import unittest

from PIL import Image

from desk_preview import create_tls, frames, serve
from relay import RelayEndpoint, RelayServer


class RelayTest(unittest.TestCase):
    def test_authenticated_relay_carries_pinned_end_to_end_tls(self):
        stopped = threading.Event()
        key, route = secrets.token_bytes(32), secrets.token_bytes(16)
        ticket = b'0123456789abcdef0123456789abcdef'
        failures = []
        with RelayServer(('127.0.0.1', 0), key) as relay, tempfile.TemporaryDirectory() as directory:
            router = threading.Thread(target=relay.serve_forever)
            router.start()
            context, fingerprint = create_tls(directory)
            endpoint = RelayEndpoint(relay.server_address, route, key)

            def host():
                try:
                    serve('127.0.0.1', 0, ticket, context, stopped, lambda _: None,
                          lambda: Image.new('RGB', (32, 32), 'navy'), relay=endpoint)
                except Exception as exc:
                    failures.append(exc)

            peer = threading.Thread(target=host)
            peer.start()
            try:
                unknown = RelayEndpoint(relay.server_address, route, bytes(32))
                with self.assertRaisesRegex(ValueError, '認証'):
                    unknown.connect(b'V', stopped, time.monotonic() + 1)
                with self.assertRaisesRegex(ValueError, '指紋'):
                    next(frames('127.0.0.1', 0, ticket, '0' * 64, stopped, relay=endpoint))
                stream = frames('127.0.0.1', 0, ticket, fingerprint, stopped, relay=endpoint)
                try:
                    image, _ = next(stream)
                    self.assertEqual(image.size, (32, 32))
                    stopped.set()
                    self.assertIsNone(next(stream, None))
                finally:
                    stream.close()
            finally:
                stopped.set()
                peer.join(4)
                relay.shutdown()
                router.join(2)
            self.assertFalse(peer.is_alive())
            self.assertEqual(failures, [])
