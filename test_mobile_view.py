import http.client
import io
import threading
import unittest
from time import monotonic
from unittest.mock import Mock
from urllib.parse import urlsplit

from PIL import Image

from mobile_view import BrowserServer, BrowserSession, private_url


ORIGIN = 'https://pc.example.ts.net:8443'
HOST = 'pc.example.ts.net:8443'


class MobileViewTest(unittest.TestCase):
    def setUp(self):
        self.capture = Mock(side_effect=lambda: Image.new('RGB', (1600, 900), '#112e60'))
        self.session = BrowserSession(ORIGIN, self.capture)
        self.server = BrowserServer(self.session, port=0)
        worker = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .05})
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, data=None, **headers):
        address, port = self.server.server_address
        client = http.client.HTTPConnection(address, port, timeout=3)
        headers.setdefault('Host', HOST)
        try:
            client.request(method, path, body=data, headers=headers)
            response = client.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            client.close()

    def join(self, ticket=None, origin=ORIGIN):
        return self.request('POST', '/join', data=self.session.ticket if ticket is None else ticket,
                            Origin=origin, **{'Content-Type': 'text/plain'})

    def test_private_origin_and_secure_single_view(self):
        invite = urlsplit(self.session.invitation_url())
        self.assertEqual((invite.scheme, invite.netloc, invite.path, invite.query), ('https', HOST, '/', ''))
        self.assertEqual(invite.fragment, f'invite={self.session.ticket}')
        self.assertEqual(self.server.server_address[0], '127.0.0.1')
        self.assertEqual(self.request('GET', '/', Host='other.example')[0], 404)
        status, headers, body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertNotIn(self.session.ticket.encode(), body)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.request('GET', '/frame')[0], 401)
        self.assertEqual(self.join(origin='https://other.example')[0], 403)
        self.assertEqual(self.join(ticket='x' * 24)[0], 401)
        self.capture.assert_not_called()

        status, headers, _ = self.join(ticket=invite.fragment.removeprefix('invite='))
        self.assertEqual(status, 200)
        cookie, *flags = headers['Set-Cookie'].split('; ')
        self.assertTrue({'Secure', 'HttpOnly', 'SameSite=Strict'}.issubset(flags))
        self.assertEqual(self.join()[0], 401)
        status, headers, jpeg = self.request('GET', '/frame', Cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'image/jpeg')
        with Image.open(io.BytesIO(jpeg)) as image:
            self.assertEqual(image.size, (1280, 720))
        self.session.stop()
        self.assertEqual(self.request('GET', '/frame', Cookie=cookie)[0], 401)

    def test_expired_ticket_and_url_scope(self):
        self.session.expires = monotonic() - 1
        self.assertEqual(self.join()[0], 401)
        self.assertEqual(private_url(ORIGIN + '/'), ORIGIN)
        for url in ('http://pc.example.ts.net', 'https://192.168.1.1', 'https://pc.example.ts.net.evil',
                    'https://user@pc.example.ts.net', ORIGIN + '/private'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                private_url(url)
