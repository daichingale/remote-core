"""Explicit, bounded file delivery over an authenticated session."""

import hashlib
import hmac
import os
from pathlib import Path
import socket
import stat
import struct
import tempfile
import time

FILE_MARKER = 0xFFFFFFFF
MAX_FILE = 32 * 1024 * 1024
MAX_NAME = 512
CHUNK = 64 * 1024
OFFER = struct.Struct('!QH')


def advertised_file_name(name):
    encoded = name.encode('utf-8')
    if (not encoded or len(encoded) > MAX_NAME or name in ('.', '..')
            or any(c in '/\\:' or ord(c) < 32 for c in name)):
        raise ValueError('ファイル名を送信できません。')
    return encoded


def wait_decision(connection, stop, timeout=30):
    deadline = time.monotonic() + timeout
    original = connection.gettimeout()
    try:
        connection.settimeout(.25)
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                result = connection.recv(1)
            except socket.timeout:
                continue
            if result in (b'Y', b'N'):
                return result == b'Y'
            raise EOFError('ファイル転送が終了しました。')
        raise TimeoutError('ファイルの受信確認を終了しました。')
    finally:
        connection.settimeout(original)


def send_file(connection, marker, path, stop):
    name = advertised_file_name(path.name)
    with path.open('rb') as source:
        details = os.fstat(source.fileno())
        remaining = details.st_size
        if remaining > MAX_FILE or not stat.S_ISREG(details.st_mode):
            raise ValueError('32 MB以下の通常ファイルのみ送信できます。')
        connection.sendall(marker + OFFER.pack(remaining, len(name)) + name)
        if not wait_decision(connection, stop):
            return False
        digest = hashlib.sha256()
        while remaining:
            if stop.is_set():
                raise EOFError('ファイル転送を停止しました。')
            chunk = source.read(min(CHUNK, remaining))
            if not chunk:
                raise EOFError('送信中にファイルの内容が変更されました。')
            connection.sendall(chunk)
            digest.update(chunk)
            remaining -= len(chunk)
        connection.sendall(digest.digest())
        return wait_decision(connection, stop, timeout=5)


def read_offer(connection, receive):
    size, length = OFFER.unpack(receive(connection, OFFER.size))
    if size > MAX_FILE or not 0 < length <= MAX_NAME:
        raise ValueError('ファイル転送の情報が不正です。')
    name = receive(connection, length).decode('utf-8')
    advertised_file_name(name)
    return name, size


def receive_file(connection, receive, target, size, stop):
    target = Path(target)
    if target.exists():
        connection.sendall(b'N')
        return False
    partial = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', prefix='.remote-core-', dir=target.parent,
                                         delete=False) as output:
            partial = Path(output.name)
            connection.sendall(b'Y')
            digest = hashlib.sha256()
            remaining = size
            while remaining:
                if stop.is_set():
                    raise EOFError('ファイル受信を停止しました。')
                chunk = receive(connection, min(CHUNK, remaining))
                output.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
        if not hmac.compare_digest(receive(connection, digest.digest_size), digest.digest()):
            connection.sendall(b'N')
            raise ValueError('ファイルの整合性確認に失敗しました。')
        # Windows rename is atomic within the directory and rejects existing destinations.
        partial.rename(target)
        connection.sendall(b'Y')
        return True
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)
