from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

from mobile_standby import MobileStandby, RUN_NAME, forget_standby, load_standby, save_standby
from mobile_view import BrowserRegistration


class MobileStandbyTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / 'Remote Core' / 'mobile-standby.json'
        self.enterContext(patch('mobile_standby.config_path', return_value=self.path))
        self.registry = self.enterContext(patch('mobile_standby.winreg'))
        self.settings = MobileStandby('https://pc.example.ts.net:8443', 'DISPLAY1', False, False, False)
        self.registration = BrowserRegistration('d' * 64, 'owner@example.com', int(time()) + 60)

    def test_save_for_next_login_and_forget(self):
        self.assertIsNone(load_standby())
        save_standby(self.settings, self.registration)
        self.assertEqual(load_standby().registration, self.registration)
        self.assertEqual(load_standby().origin, self.settings.origin)
        self.assertEqual(load_standby().control, self.settings.control)
        self.assertTrue(self.registry.SetValueEx.call_args.args[-1].endswith(' --mobile-standby'))
        forget_standby()
        self.registry.DeleteValue.assert_called_once()
        self.assertEqual(self.registry.DeleteValue.call_args.args[-1], RUN_NAME)
        self.assertIsNone(load_standby())

    def test_startup_setting_failure_keeps_host_unregistered(self):
        self.registry.SetValueEx.side_effect = OSError
        with self.assertRaises(OSError):
            save_standby(self.settings, self.registration)
        self.assertIsNone(load_standby())
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_invalid_config_is_rejected_and_can_be_removed(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b'\xff')
        with self.assertRaises(OSError):
            load_standby()
        forget_standby()
        self.assertIsNone(load_standby())
