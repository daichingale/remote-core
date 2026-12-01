"""Open an existing RustDesk client to compare a user-selected session."""

import os
from pathlib import Path
import re
import subprocess


def connection_command(device_id, executable=None):
    device_id = device_id.strip()
    if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{2,31}', device_id) is None:
        raise ValueError('RustDesk IDは半角英数字・ハイフン・下線で入力してください。')
    root = Path(os.environ.get('ProgramFiles', r'C:\Program Files'))
    executable = Path(executable) if executable else root / 'RustDesk' / 'rustdesk.exe'
    if not executable.is_file():
        raise FileNotFoundError('インストール済みのRustDeskを確認できませんでした。')
    return [str(executable), '--connect', device_id]


def launch(device_id):
    return subprocess.Popen(connection_command(device_id))
