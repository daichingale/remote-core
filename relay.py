"""Authenticated, paired byte relay. Remote Core TLS is carried end to end."""

import argparse
from dataclasses import dataclass, field
import hmac
import ipaddress
from pathlib import Path
import secrets
import select
import socket
import socketserver
import struct
import threading
import time

AUTH = struct.Struct('!c16s32s')
MAX_WAIT = 125
ROLES = (b'H', b'V')


def exact(stream, count):
    result = bytearray()
    while len(result) < count:
        part = stream.recv(count - len(result))
        if not part:
            raise EOFError('リレーとの接続が切れました。')
        result.extend(part)
    return bytes(result)


def token(value, length):
    result = bytes.fromhex(value)
    if len(result) != length or len(value) != 2 * length:
        raise ValueError(f'{length * 2}桁の16進数を指定してください。')
    return result


def load_key(path):
    return token(Path(path).read_text(encoding='utf-8-sig').strip(), 32)


@dataclass(frozen=True)
class RelayEndpoint:
    address: tuple[str, int]
    route: bytes
    key: bytes = field(repr=False)

    def connect(self, role, stop, deadline):
        if stop.is_set() or time.monotonic() >= deadline:
            raise TimeoutError('リレー接続を終了しました。')
        channel = socket.create_connection(self.address, timeout=2)
        try:
            challenge = exact(channel, 32)
            signature = hmac.digest(self.key, challenge + role + self.route, 'sha256')
            channel.sendall(AUTH.pack(role, self.route, signature))
            if exact(channel, 1) != b'W':
                raise ValueError('リレー認証に失敗したか、同じ接続先が使用中です。')
            channel.settimeout(.2)
            while not stop.is_set() and time.monotonic() < deadline:
                try:
                    marker = exact(channel, 1)
                except socket.timeout:
                    continue
                if marker != b'P':
                    raise ValueError('リレーへの登録が拒否されました。')
                channel.settimeout(2)
                peer = socket.inet_ntoa(exact(channel, 4))
                local = socket.inet_ntoa(exact(channel, 4))
                return channel, (peer, local)
            raise TimeoutError('リレーで相手を確認できませんでした。')
        except BaseException:
            channel.close()
            raise


@dataclass
class WaitingPeer:
    role: bytes
    stream: socket.socket
    address: str
    paired: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)


class RelayServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, key):
        self.key = key
        self.waiting = {}
        self.lock = threading.Lock()
        self.capacity = threading.BoundedSemaphore(32)
        super().__init__(address, RelayHandler)

    def process_request(self, request, client_address):
        if not self.capacity.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.capacity.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.capacity.release()


class RelayHandler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            self.join()
        except (OSError, EOFError):
            return

    def join(self):
        stream = self.request
        stream.settimeout(3)
        challenge = secrets.token_bytes(32)
        stream.sendall(challenge)
        role, route, signature = AUTH.unpack(exact(stream, AUTH.size))
        expected = hmac.digest(self.server.key, challenge + role + route, 'sha256')
        if role not in ROLES or not hmac.compare_digest(signature, expected):
            stream.sendall(b'N')
            return

        with self.server.lock:
            first = self.server.waiting.get(route)
            if first is not None and first.role == role:
                stream.sendall(b'N')
                return
            stream.sendall(b'W')
            if first is None:
                current = WaitingPeer(role, stream, self.client_address[0])
                self.server.waiting[route] = current
            else:
                del self.server.waiting[route]
                first.paired.set()

        if first is None:
            self.wait_for_pair(route, current)
            return
        try:
            first_ip = socket.inet_aton(first.address)
            second_ip = socket.inet_aton(self.client_address[0])
            first.stream.sendall(b'P' + second_ip + first_ip)
            stream.sendall(b'P' + first_ip + second_ip)
            forward(first.stream, stream)
        finally:
            first.done.set()

    def wait_for_pair(self, route, current):
        deadline = time.monotonic() + MAX_WAIT
        while time.monotonic() < deadline:
            if current.paired.wait(.15) or select.select([current.stream], [], [], 0)[0]:
                break
        with self.server.lock:
            if self.server.waiting.get(route) is current:
                del self.server.waiting[route]
                return
        current.done.wait()


def forward(first, second):
    while True:
        ready, _, _ = select.select([first, second], [], [], 30)
        if not ready:
            return
        for source in ready:
            payload = source.recv(65536)
            if not payload:
                return
            (second if source is first else first).sendall(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', default='127.0.0.1', type=lambda value: str(ipaddress.IPv4Address(value)))
    parser.add_argument('--port', type=int, default=49436)
    parser.add_argument('--key-file', type=Path, required=True)
    args = parser.parse_args()
    try:
        with RelayServer((args.bind, args.port), load_key(args.key_file)) as server:
            print(f'Relay listening on {args.bind}:{server.server_address[1]}')
            server.serve_forever()
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
