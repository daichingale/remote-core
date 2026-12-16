"""Exercise the real host entry point with synthetic display and Tk adapters."""
from tempfile import TemporaryDirectory
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from mobile_host import run_mobile_host
from mobile_standby import MobileStandby, startup_command
from mobile_view import BrowserRegistration


class HostWindowTest(unittest.TestCase):
    def host(self, *, fail_bind=False, registered=True):
        root, button = MagicMock(), MagicMock()
        button.side_effect = lambda *args, **kwargs: MagicMock()
        monitor = MagicMock()
        monitor.current.return_value = 0
        display = SimpleNamespace(label='Synthetic', device='DISPLAY1', bounds=(0, 0, 800, 600))
        registration = BrowserRegistration('a' * 64, 'owner@example.invalid', int(time()) + 300)
        saved = MobileStandby('https://host.example.ts.net:8443', display.device, False, False, False, registration)
        p = self.enterContext
        p(patch('mobile_host.tk.Tk', return_value=root))
        p(patch('mobile_host.tk.BooleanVar'))
        p(patch('mobile_host.tk.StringVar'))
        p(patch('mobile_host.ttk'))
        p(patch('mobile_host.ttk.Button', button))
        p(patch('mobile_host.ttk.Combobox', return_value=monitor))
        p(patch('mobile_host.configure'))
        p(patch('mobile_host.list_displays', return_value=[display]))
        p(patch('mobile_host.virtual_bounds', return_value=display.bounds))
        p(patch('mobile_host.load_standby', return_value=saved if registered else None))
        p(patch('mobile_host.Thread'))
        capture = p(patch('mobile_host.capture_display'))
        server = MagicMock()

        def bind(session):
            if fail_bind:
                raise OSError('bind failed')
            server.session = session
            return server

        binder = p(patch('mobile_host.BrowserServer', side_effect=bind))
        run_mobile_host(startup=True)
        return root, button, server, binder, capture

    def test_sign_in_and_close_keep_registered_listener_available_until_stop(self):
        root, button, server, binder, capture = self.host()
        binder.assert_not_called()
        root.after_idle.call_args.args[0]()
        root.iconify.assert_called_once()
        root.protocol.call_args.args[1]()
        self.assertEqual(root.iconify.call_count, 2)
        self.assertEqual(server.session.status(), 'active')
        self.assertIsNone(server.session.frame(b'unregistered', -1))
        capture.assert_not_called()
        server.shutdown.assert_not_called()
        root.destroy.assert_not_called()

        stop = next(call.kwargs['command'] for call in button.call_args_list
                    if call.kwargs.get('text') == '停止（一時）')
        stop()
        server.shutdown.assert_called_once()
        server.server_close.assert_called_once()
        self.assertEqual(server.session.status(), 'closed')
        root.protocol.call_args.args[1]()
        root.destroy.assert_called_once()

    def test_startup_error_remains_visible(self):
        root, _, _, binder, _ = self.host(fail_bind=True)
        root.after_idle.call_args.args[0]()
        binder.assert_called_once()
        root.iconify.assert_not_called()

    def test_no_registration_never_starts_automatically(self):
        root, _, _, binder, _ = self.host(registered=False)
        root.after_idle.assert_not_called()
        binder.assert_not_called()


class StartupExecutableTest(unittest.TestCase):
    def test_use_windowed_python_when_available(self):
        from pathlib import Path
        with TemporaryDirectory(prefix='Remote Core ') as folder:
            python = Path(folder, 'python.exe')
            windowed = python.with_name('pythonw.exe')
            with patch('mobile_standby.sys.executable', str(python)):
                self.assertTrue(startup_command().startswith(f'"{python}" '))
                windowed.touch()
                command = startup_command()
                self.assertTrue(command.startswith(f'"{windowed}" '))
                self.assertTrue(command.endswith('remote_core.py" --mobile-standby'))
