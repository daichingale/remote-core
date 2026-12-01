import unittest

from invitation import create_invitation, lan_address, parse_pairing


TICKET = 'ABCDEF0123456789' * 2
FP = '1A' * 32
CODE = f'{TICKET}.{FP}'


class InvitationTest(unittest.TestCase):
    def test_round_trip_uses_embedded_port(self):
        text = create_invitation('192.168.1.25', 50125, TICKET, FP)
        self.assertEqual(text, f'RC1 192.168.1.25:50125 {CODE.lower()}')
        parsed = parse_pairing(f' {text}\r\n', '127.0.0.1', 49435)
        self.assertEqual((parsed.address, parsed.port), ('192.168.1.25', 50125))
        self.assertEqual(parsed.ticket, TICKET.lower().encode())
        self.assertEqual(parsed.fingerprint, FP.lower())
        self.assertNotIn(TICKET.lower(), repr(parsed))
        self.assertNotIn(FP.lower(), repr(parsed))

    def test_legacy_and_disallowed_scopes(self):
        self.assertEqual(parse_pairing(CODE, '172.16.2.3', 49435).port, 49435)
        for value in ('8.8.8.8', '0.0.0.0', '192.0.2.1', 'private.example', '192.168.001.001', '::1'):
            with self.assertRaises(ValueError):
                lan_address(value)
        for address, port in (('8.8.8.8', 49435), ('127.0.0.1', 0), ('127.0.0.1', True)):
            with self.assertRaises(ValueError):
                parse_pairing(CODE, address, port)

    def test_rejects_malformed_without_echoing_code(self):
        invalid = (f'RC1 127.0.0.1:65536 {CODE}', f'RC1 127.0.0.1:４９４３５ {CODE}',
                   f'RC1  127.0.0.1:49435 {CODE}', f'RC1 127.0.0.1:49435 {CODE} extra',
                   f'RC1 8.8.8.8:49435 {CODE}', CODE[:8] + ' ' + CODE[9:], ' ' * 160 + CODE)
        for text in invalid:
            with self.assertRaises(ValueError) as result:
                parse_pairing(text, '127.0.0.1', 49435)
            self.assertNotIn(TICKET, str(result.exception))
