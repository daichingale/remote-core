import http.client
import hashlib
import io
import json
import threading
import unittest
from time import monotonic, time
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from PIL import Image

from mobile_view import (BrowserRegistration, BrowserServer, BrowserSession, FRAME_BURST_BYTES,
                         FRAME_BYTES_PER_SECOND, REMEMBERED_COOKIE, private_url)
from remote_input import EVENT, LEFT_DOWN, MOVE
from test_remote_input import Recorder


ORIGIN = 'https://pc.example.ts.net:8443'
HOST = 'pc.example.ts.net:8443'


class MobileViewTest(unittest.TestCase):
    def setUp(self):
        self.capture = Mock(side_effect=lambda index: Image.new('RGB', (1600, 900), ['#112e60', '#80a012'][index]))
        self.session = BrowserSession(ORIGIN, self.capture, ['ディスプレイ1'])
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

    def command(self, path, data, cookie='', generation=1, origin=ORIGIN):
        return self.request('POST', path, data=data, Cookie=cookie, Origin=origin,
                            **{'Content-Type': 'application/octet-stream', 'X-Remote-Generation': str(generation)})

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
        self.assertEqual(self.command('/input', EVENT.pack(LEFT_DOWN, 1, 1), cookie)[0], 403)
        self.assertEqual(self.command('/display', b'\1', cookie)[0], 400)
        status, headers, jpeg = self.request('GET', '/frame', Cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'image/jpeg')
        with Image.open(io.BytesIO(jpeg)) as image:
            self.assertEqual(image.size, (640, 360))
        self.session.next_frame = 0
        status, _, body = self.request('GET', '/frame', Cookie=cookie, **{'X-Remote-Frame': headers['X-Remote-Frame']})
        self.assertEqual((status, body), (204, b''))
        self.session.stop()
        self.assertEqual(self.request('GET', '/frame', Cookie=cookie)[0], 401)

    def test_authorized_control_and_display_generation(self):
        recorders = [Recorder(), Recorder()]
        for recorder in recorders:
            recorder.text = Mock()
        self.session.displays.append('ディスプレイ2')
        self.session.input_factory = recorders.__getitem__
        status, headers, body = self.join()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {'displays': self.session.displays, 'display': 0, 'generation': 1, 'control': True})
        cookie = headers['Set-Cookie'].split(';', 1)[0]
        down = EVENT.pack(LEFT_DOWN, 33, 55)
        self.assertEqual(self.command('/input', down, cookie)[0], 409)
        first = self.request('GET', '/frame', Cookie=cookie)
        self.assertEqual(self.command('/input', down, cookie, origin='https://other.example')[0], 403)
        self.assertEqual(self.command('/input', down)[0], 403)
        self.assertEqual(self.command('/input', down, cookie)[0], 204)
        self.assertEqual(recorders[0].events, [('move', 33, 55), ('button', 'left', True)])
        status, _, body = self.command('/display', b'\1', cookie)
        self.assertEqual((status, json.loads(body)), (200, {'generation': 2}))
        self.assertEqual(recorders[0].events[-1], ('button', 'left', False))
        second = self.request('GET', '/frame', Cookie=cookie, **{'X-Remote-Frame': first[1]['X-Remote-Frame']})
        self.assertEqual((second[0], second[1]['X-Remote-Generation']), (200, '2'))
        self.assertNotEqual(first[2], second[2])
        self.assertEqual(self.command('/input', down, cookie)[0], 409)
        self.assertEqual(self.command('/input', EVENT.pack(MOVE, 65000, 100), cookie, generation=2)[0], 204)
        self.assertEqual(recorders[1].events, [('move', 65000, 100)])
        self.assertEqual(self.command('/text', '日本語'.encode(), cookie, generation=2)[0], 204)
        recorders[1].text.assert_called_once_with('日本語')
        self.assertEqual(self.command('/text', b'\x00', cookie, generation=2)[0], 400)
        self.assertEqual(self.command('/input', down, cookie, generation=2)[0], 204)
        self.session.last_input = monotonic() - 3
        self.assertEqual(self.session.status(), 'active')
        self.assertEqual(recorders[1].events[-1], ('button', 'left', False))
        self.assertEqual(self.command('/input', down, cookie, generation=2)[0], 204)
        self.session.stop()
        self.assertEqual(recorders[1].events[-1], ('button', 'left', False))

    def test_expired_ticket_and_url_scope(self):
        self.session.expires = monotonic() - 1
        self.assertEqual(self.join()[0], 401)
        self.assertEqual(private_url(ORIGIN + '/'), ORIGIN)
        for url in ('http://pc.example.ts.net', 'https://192.168.1.1', 'https://pc.example.ts.net.evil',
                    'https://user@pc.example.ts.net', ORIGIN + '/private'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                private_url(url)

    def test_registered_browser_reconnects_with_cookie_and_matching_tailscale_account(self):
        self.session = self.server.session = BrowserSession(
            ORIGIN, self.capture, ['ディスプレイ1'], register_device=Mock())
        register_device = self.session.register_device
        login = {'Tailscale-User-Login': 'owner@example.com'}
        join_headers = {'Origin': ORIGIN, 'Content-Type': 'text/plain'}
        ticket = self.session.ticket
        self.assertEqual(self.request('POST', '/join', ticket, **join_headers)[0], 401)
        register_device.side_effect = OSError
        refused = self.request('POST', '/join', ticket, **join_headers, **login)
        self.assertEqual(refused[0], 503)
        self.assertNotIn('Set-Cookie', refused[1])
        register_device.reset_mock(side_effect=True)
        joined = self.request('POST', '/join', ticket, **join_headers, **login)
        self.assertEqual(joined[0], 200)
        self.assertTrue(json.loads(joined[2])['remembered'])
        cookie, *flags = joined[1]['Set-Cookie'].split('; ')
        self.assertTrue(cookie.startswith(REMEMBERED_COOKIE + '='))
        self.assertTrue({'Secure', 'HttpOnly', 'SameSite=Strict', 'Max-Age=15552000'}.issubset(flags))
        registration = register_device.call_args.args[0]
        self.assertEqual(registration.digest, hashlib.sha256(cookie.split('=', 1)[1].encode()).hexdigest())
        self.assertEqual(self.request('POST', '/join', ticket, **join_headers, **login)[0], 401)
        self.session.stop()
        self.assertEqual(self.request('GET', '/session', Cookie=cookie, **login)[0], 401)

        self.session = self.server.session = BrowserSession(
            ORIGIN, self.capture, ['ディスプレイ1'], registration=registration)
        self.assertEqual(self.request('POST', '/join', self.session.ticket, **join_headers, **login)[0], 401)
        for path in ('/session', '/frame'):
            self.assertEqual(self.request('GET', path, **login)[0], 401)
            self.assertEqual(self.request('GET', path, Cookie=cookie)[0], 401)
            self.assertEqual(self.request('GET', path, Cookie=cookie,
                                          **{'Tailscale-User-Login': 'other@example.com'})[0], 401)
        self.capture.assert_not_called()
        status, headers, body = self.request('GET', '/session', Cookie=cookie, **login)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertFalse(json.loads(body)['control'])
        self.assertEqual(self.request('GET', '/frame', Cookie=cookie, **login)[0], 200)

        self.session.registration = BrowserRegistration(registration.digest, registration.login, int(time()) - 1)
        self.assertEqual(self.request('GET', '/session', Cookie=cookie, **login)[0], 401)
        self.assertEqual(self.request('GET', '/frame', Cookie=cookie, **login)[0], 401)

    def test_registered_browser_recovers_after_capture_is_temporarily_unavailable(self):
        token = b'D' * 32
        registration = BrowserRegistration(hashlib.sha256(token).hexdigest(), 'owner@example.com', int(time()) + 60)
        headers = {'Tailscale-User-Login': registration.login, 'Cookie': f'{REMEMBERED_COOKIE}={token.decode()}'}
        self.session = self.server.session = BrowserSession(
            ORIGIN, self.capture, ['ディスプレイ1'], registration=registration)
        first = self.request('GET', '/frame', **headers)
        original_capture = self.capture.side_effect
        self.capture.side_effect = OSError
        self.session.next_frame = 0
        self.assertEqual(self.request('GET', '/frame', **headers)[0], 503)
        self.assertIsNone(self.session.jpeg)
        self.capture.side_effect = original_capture
        self.session.next_frame = 0
        resumed = self.request('GET', '/frame', **headers)
        self.assertEqual(resumed[0], 200)
        self.assertNotEqual(first[1]['X-Remote-Generation'], resumed[1]['X-Remote-Generation'])

    def test_frame_budget_is_shared_and_kept_when_switching_displays(self):
        self.session.displays.append('Second display')
        _, headers, _ = self.join()
        cookie = headers['Set-Cookie'].split(';', 1)[0]
        started = self.session.budget_updated
        total = 0
        throttled = False
        with patch('mobile_view.monotonic') as clock:
            for tick in range(61):
                elapsed = tick / 2
                clock.return_value = started + elapsed
                if tick == 10:
                    self.assertEqual(self.command('/display', b'\1', cookie)[0], 200)
                # A second tab may ask for the same frame, but it shares the allowance.
                for _ in range(2):
                    status, headers, jpeg = self.request('GET', '/frame', Cookie=cookie)
                    self.assertIn(status, (200, 204))
                    throttled |= status == 204
                    total += len(jpeg)
                self.assertLessEqual(total, FRAME_BURST_BYTES + FRAME_BYTES_PER_SECOND * elapsed)
        self.assertTrue(throttled)
        self.assertGreater(total, FRAME_BURST_BYTES)

    def test_detailed_frames_can_fit_the_allowance_in_both_presets(self):
        for quality in ((640, 45), (1280, 72)):
            with self.subTest(quality=quality):
                def capture(_):
                    return Image.effect_noise((1280, 900), 90).convert('RGB')

                self.session = self.server.session = BrowserSession(ORIGIN, capture, ['Display'], quality=quality)
                _, headers, _ = self.join()
                cookie = headers['Set-Cookie'].split(';', 1)[0]
                status, _, jpeg = self.request('GET', '/frame', Cookie=cookie)
                self.assertEqual(status, 200)
                self.assertLessEqual(len(jpeg), 8192 if quality[0] == 640 else FRAME_BURST_BYTES)
                with Image.open(io.BytesIO(jpeg)) as image:
                    image.load()
                    self.assertLess(image.width, quality[0])
