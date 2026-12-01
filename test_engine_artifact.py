import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from engine_artifact import verified_executable, verified_sciter


class ArtifactTest(unittest.TestCase):
    def test_sidecar_must_match_the_manifest(self):
        sidecar = self.directory / 'sciter.dll'
        sidecar.write_bytes(self.valid_pe)
        self.manifest.write_text(json.dumps({'sciter_sha256': hashlib.sha256(self.valid_pe).hexdigest()}),
                                 encoding='utf-8')
        self.assertEqual(verified_sciter(self.manifest), sidecar.resolve())
        sidecar.write_bytes(self.valid_pe + b'changed')
        with self.assertRaises(ValueError):
            verified_sciter(self.manifest)

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.binary = self.directory / 'engine.EXE'
        self.manifest = self.directory / 'engine.json'
        self.valid_pe = bytearray(96)
        self.valid_pe[:2] = b'MZ'
        struct.pack_into('<I', self.valid_pe, 0x3c, 64)
        self.valid_pe[64:70] = b'PE\x00\x00\x64\x86'
        self.binary.write_bytes(self.valid_pe)

    def write_manifest(self, executable='engine.EXE', digest=None):
        self.manifest.write_text(json.dumps({'executable': executable,
                                             'sha256': digest or hashlib.sha256(self.binary.read_bytes()).hexdigest()}),
                                 encoding='utf-8')

    def test_accepts_pinned_x64_file(self):
        self.write_manifest(digest=hashlib.sha256(self.valid_pe).hexdigest().upper())
        self.assertEqual(verified_executable(self.manifest), self.binary.resolve())

    def test_rejects_path_digest_machine_and_unbounded_header(self):
        for illegal in ('..\\engine.exe', 'nested/engine.exe', 'C:engine.exe', 'engine.exe:stream',
                        'a:engine.exe', 'engine..backup.exe', 'engine.exe:stream.exe'):
            self.write_manifest(executable=illegal)
            with self.assertRaises(ValueError):
                verified_executable(self.manifest)
        self.write_manifest(digest='0' * 64)
        with self.assertRaises(ValueError):
            verified_executable(self.manifest)
        self.valid_pe[68:70] = b'\x4c\x01'
        self.binary.write_bytes(self.valid_pe)
        self.write_manifest()
        with self.assertRaises(ValueError):
            verified_executable(self.manifest)
        struct.pack_into('<I', self.valid_pe, 0x3c, 0x7fffffff)
        self.binary.write_bytes(self.valid_pe)
        self.write_manifest()
        with self.assertRaises(ValueError):
            verified_executable(self.manifest)

    def test_rejects_oversize_manifest(self):
        self.manifest.write_text(' ' * 4097, encoding='utf-8')
        with self.assertRaises(ValueError):
            verified_executable(self.manifest)

    def test_rejects_nonstring_digest_and_multibyte_overflow(self):
        self.manifest.write_text(json.dumps({'executable': self.binary.name, 'sha256': 123}), encoding='utf-8')
        with self.assertRaises(ValueError):
            verified_executable(self.manifest)
        self.manifest.write_text(json.dumps({'executable': self.binary.name,
                                             'sha256': hashlib.sha256(self.valid_pe).hexdigest(),
                                             'note': '画' * 1500}, ensure_ascii=False), encoding='utf-8')
        with self.assertRaises(ValueError):
            verified_executable(self.manifest)
