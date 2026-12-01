from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

from native_engine import build_command, direct_target, isolated_environment, launch_verified, parse_probe


class NativeEngineTest(unittest.TestCase):
    def test_pinned_engine_receives_a_validated_direct_address(self):
        manifest = Path('engine.json')
        with patch('native_engine.verified_executable', return_value=Path('native.exe')) as verify:
            self.assertEqual(build_command(manifest), ['native.exe'])
            self.assertEqual(build_command(manifest, '192.168.1.20:21120'),
                             ['native.exe', '--connect', '192.168.1.20:21120'])
            verify.assert_called_with(manifest)

    def test_rejects_public_addresses_option_strings_and_out_of_range_ports(self):
        for invalid in ('8.8.8.8', '0.0.0.0', '127.0.0.1:0', '127.0.0.1:65536',
                        '127.0.0.1:21118 --password value', '127.0.0.1:²', 'host.example'):
            with self.assertRaises(ValueError):
                direct_target(invalid)

    def test_probe_requires_the_isolated_path_and_namespace(self):
        executable = Path('build/native.exe').resolve()
        settings = executable.parent / 'remote-core-lab' / 'config'
        pipe = r'\\.\pipe\RemoteCoreLab\query'
        result = f'REMOTE_CORE_LAB_INFO_V1\nRemoteCoreLab\n{settings}\n{pipe}\n'
        self.assertEqual(parse_probe(result, executable), ('RemoteCoreLab', str(settings)))
        with self.assertRaises(ValueError):
            parse_probe(result.replace('RemoteCoreLab\\query', 'RustDesk\\query'), executable)

    def test_failed_isolation_probe_prevents_launch(self):
        with (patch('native_engine.build_command', return_value=['native.exe']) as build,
              patch('native_engine.verified_sciter'),
              patch('native_engine.verified_ui'),
              patch('native_engine.probe', side_effect=ValueError),
              patch('native_engine.subprocess.Popen') as run):
            with self.assertRaises(ValueError):
                launch_verified(Path('manifest.json'), '127.0.0.1')
        build.assert_called_once_with(Path('manifest.json'), '127.0.0.1')
        run.assert_not_called()

    def test_unverified_dll_prevents_all_execution(self):
        with (patch('native_engine.build_command', return_value=['native.exe']),
              patch('native_engine.verified_sciter', side_effect=ValueError),
              patch('native_engine.probe') as probe):
            with self.assertRaises(ValueError):
                launch_verified(Path('manifest.json'))
        probe.assert_not_called()

    def test_native_process_temp_folder_is_private_and_custom_settings_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder).resolve()
            engine = directory / 'RemoteCoreLab.exe'
            environment = isolated_environment(engine)
            temp = directory / 'remote-core-lab' / 'temp'
            self.assertEqual(environment['TEMP'], str(temp))
            self.assertEqual(environment['TMP'], str(temp))
            self.assertTrue(temp.is_dir())
            (directory / 'custom.txt').write_text('unexpected')
            with self.assertRaises(ValueError):
                isolated_environment(engine)
