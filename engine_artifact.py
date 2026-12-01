"""Verify local native artifacts against an explicitly selected manifest."""

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
import struct

FILENAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*\.exe', re.IGNORECASE | re.ASCII)
DIGEST = re.compile(r'[0-9a-fA-F]{64}')
UI_FILE = re.compile(r'[A-Za-z0-9_-]+\.(?:html|css|tis)', re.ASCII)
UI_ENTRY_POINTS = frozenset(('index.html', 'remote.html', 'cm.html', 'install.html'))


def _manifest(path):
    path = path.resolve(strict=True)
    with path.open('rb') as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError('Manifest exceeds 4096 bytes')
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError('Invalid JSON in manifest') from exc
    if not isinstance(data, dict):
        raise ValueError('Manifest must be a JSON object')
    return path.parent, data


def _verified_pe(directory, name, expected):
    if not isinstance(expected, str) or not DIGEST.fullmatch(expected):
        raise ValueError('Invalid SHA-256 in manifest')
    path = (directory / name).resolve(strict=True)
    if path.parent != directory or not path.is_file():
        raise ValueError('Artifact must be a regular file beside the manifest')

    with path.open('rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('Artifact must be a regular file')
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b'MZ':
            raise ValueError('Invalid PE header')
        offset, = struct.unpack_from('<I', header, 0x3C)
        if not 64 <= offset <= 1_048_576:
            raise ValueError('Invalid PE header offset')
        stream.seek(offset)
        if stream.read(6) != b'PE\0\0\x64\x86':
            raise ValueError('Artifact is not a Windows x64 PE')
        stream.seek(0)
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if not hmac.compare_digest(actual, expected.lower()):
            raise ValueError(f'SHA-256 mismatch for {name}')
    return path


def verified_executable(manifest: Path) -> Path:
    directory, data = _manifest(manifest)
    name = data.get('executable')
    if not isinstance(name, str) or not FILENAME.fullmatch(name) or '..' in name:
        raise ValueError('Invalid executable filename')
    return _verified_pe(directory, name, data.get('sha256'))


def verified_sciter(manifest: Path) -> Path:
    directory, data = _manifest(manifest)
    return _verified_pe(directory, 'sciter.dll', data.get('sciter_sha256'))


def ui_hashes(directory):
    ui = directory / 'src' / 'ui'
    if ui.resolve(strict=True) != ui:
        raise ValueError('UI files must be in the bundle directory')
    assets = {}
    for path in ui.iterdir():
        if (not path.is_file() or path.is_symlink() or not UI_FILE.fullmatch(path.name)
                or path.resolve(strict=True).parent != ui):
            raise ValueError('Unexpected native UI asset')
        with path.open('rb') as stream:
            assets[path.name] = hashlib.file_digest(stream, 'sha256').hexdigest()
    if not UI_ENTRY_POINTS.issubset(assets) or len(assets) > 64:
        raise ValueError('Native UI assets are incomplete or excessive')
    return dict(sorted(assets.items()))


def verified_ui(manifest: Path):
    directory, data = _manifest(manifest)
    expected = data.get('ui_assets')
    if not isinstance(expected, dict) or ui_hashes(directory) != expected:
        raise ValueError('Native UI assets do not match the manifest')
