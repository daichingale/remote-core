import json
from pathlib import Path
import struct
import tempfile
import unittest

from engine_artifact import verified_executable, verified_sciter
from native_manifest import write_manifest


class ManifestTest(unittest.TestCase):
    def test_verified_bundle_and_no_overwrite(self):
        pe = bytearray(80)
        pe[:2] = b'MZ'
        struct.pack_into('<I', pe, 0x3c, 64)
        pe[64:70] = b'PE\x00\x00\x64\x86'
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            exe, dll, manifest = (folder / name for name in ('engine.exe', 'sciter.dll', 'engine.json'))
            exe.write_bytes(pe)
            dll.write_bytes(pe + b'dll')
            self.assertEqual(write_manifest(exe, manifest), manifest.resolve())
            self.assertEqual(verified_executable(manifest), exe.resolve())
            self.assertEqual(verified_sciter(manifest), dll.resolve())
            self.assertEqual(set(json.loads(manifest.read_text())), {'executable', 'sha256', 'sciter_sha256'})
            with self.assertRaises(FileExistsError):
                write_manifest(exe, manifest)
            dll.write_bytes(b'invalid')
            other = folder / 'invalid.json'
            with self.assertRaises(ValueError):
                write_manifest(exe, other)
            self.assertFalse(other.exists())
