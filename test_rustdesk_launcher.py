from pathlib import Path
import tempfile
import unittest

from rustdesk_launcher import connection_command


class RustDeskLauncherTest(unittest.TestCase):
    def test_launch_arguments_are_only_a_validated_device_id(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / 'rustdesk.exe'
            executable.touch()
            self.assertEqual(connection_command(' 1234567 ', executable), [str(executable), '--connect', '1234567'])
            for invalid in ('--install', 'test --password secret', 'device@other', 'éèû'):
                with self.assertRaises(ValueError):
                    connection_command(invalid, executable)
