import hashlib
from pathlib import Path
import socket
import tempfile
from threading import Event
import unittest

from desk_preview import receive_exact
from transfer import advertised_file_name, receive_file


class TransferTest(unittest.TestCase):
    def test_rejects_paths_and_alternate_stream_names(self):
        for name in ('', '..', '../a', 'a\\b', 'drive:x', 'a\x00b', 'a' * 513):
            with self.assertRaises(ValueError):
                advertised_file_name(name)
        self.assertEqual(advertised_file_name('資料.txt'), '資料.txt'.encode())

    def test_checksum_failure_discards_partial_file(self):
        with tempfile.TemporaryDirectory() as directory:
            sender, receiver = socket.socketpair()
            with sender, receiver:
                target = Path(directory) / 'result.txt'
                sender.sendall(b'abc' + hashlib.sha256(b'different').digest())
                with self.assertRaisesRegex(ValueError, '整合性'):
                    receive_file(receiver, receive_exact, target, 3, Event())
                self.assertEqual(receive_exact(sender, 2), b'YN')
                self.assertEqual(list(Path(directory).iterdir()), [])
