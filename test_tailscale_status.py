import unittest

from tailscale_status import serve_urls


class ServeStatusTest(unittest.TestCase):
    def test_finds_both_private_https_ports_and_normalizes_443(self):
        site = {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:49436'}}}
        config = {'Web': {'pc.lab.ts.net:443': site, 'pc.lab.ts.net:8443': site},
                  'TCP': {'443': {'HTTPS': True}, '8443': {'HTTPS': True}}}
        self.assertEqual(serve_urls(config), ['https://pc.lab.ts.net', 'https://pc.lab.ts.net:8443'])
        config['AllowFunnel'] = {'pc.lab.ts.net:443': True}
        self.assertEqual(serve_urls(config), ['https://pc.lab.ts.net:8443'])

    def test_ignores_wrong_backend_path_and_non_https(self):
        config = {'Web': {
            'pc.lab.ts.net:443': {'Handlers': {'/other': {'Proxy': 'http://127.0.0.1:49436'}}},
            'pc.lab.ts.net:8443': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:8080'}}}},
            'TCP': {'443': {'HTTPS': True}, '8443': {'HTTPS': True}}}
        self.assertEqual(serve_urls(config), [])
        config['Web']['pc.lab.ts.net:8443']['Handlers']['/']['Proxy'] = 'http://127.0.0.1:49436'
        config['TCP']['8443'] = {'HTTPS': False}
        self.assertEqual(serve_urls(config), [])
        self.assertEqual(serve_urls({'Web': None}), [])
