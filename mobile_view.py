"""Read-only browser sessions behind a private HTTPS reverse proxy."""

import hmac
import io
import re
import secrets
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import urlsplit

from PIL import Image


PORT = 49436
COOKIE = 'remote_core_view'
TICKET_LIFETIME = 120

PAGE = '''<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Remote Core</title><link rel="stylesheet" href="/screen.css">
<main><h1>Remote Core</h1><form><label for="code">PCの招待コード</label>
<input id="code" type="password" required maxlength="24" autocomplete="off" autocapitalize="none" spellcheck="false">
<button type="submit">接続</button></form>
<p role="status"></p><img alt="共有中のPC画面" hidden></main><script src="/screen.js" defer></script></html>'''.encode('utf-8')

CSS = b'''body{margin:0;background:#111923;color:#ecf2fd;font:16px system-ui,sans-serif}
main{max-width:1000px;margin:auto;padding:1rem}h1{font-size:1.25rem}form{display:grid;gap:.65rem;max-width:22rem}
input,button{font:inherit;border:1px solid #8596ae;border-radius:.5rem;padding:.7rem}button{background:#cce3ff;color:#102139}
img{width:100%;height:auto;object-fit:contain}[hidden]{display:none!important}'''

SCRIPT = '''
const form = document.querySelector('form');
const code = document.querySelector('input');
const button = document.querySelector('button');
const status = document.querySelector('[role=status]');
const image = document.querySelector('img');
let previous;

async function view() {
    try {
        const response = await fetch('/frame', {cache: 'no-store'});
        if (!response.ok) throw Error();
        const next = URL.createObjectURL(await response.blob());
        image.src = next;
        image.hidden = false;
        if (previous) URL.revokeObjectURL(previous);
        previous = next;
        setTimeout(view, 140);
    } catch {
        image.hidden = true;
        image.removeAttribute('src');
        if (previous) URL.revokeObjectURL(previous);
        previous = undefined;
        form.hidden = false;
        button.disabled = false;
        status.textContent = '共有が終了しました。再接続にはPCで新しい共有を開始してください。';
    }
}

async function join(ticket) {
    if (button.disabled) return;
    button.disabled = true;
    code.value = '';
    try {
        const response = await fetch('/join', {method: 'POST', body: ticket,
            headers: {'Content-Type': 'text/plain'}, cache: 'no-store'});
        if (!response.ok) throw Error();
        form.hidden = true;
        status.textContent = '閲覧のみ';
        view();
    } catch {
        button.disabled = false;
        status.textContent = '接続できませんでした。共有の状態と招待コードを確認してください。';
    }
}

form.addEventListener('submit', (event) => {
    event.preventDefault();
    join(code.value.trim());
});

function openInvitation() {
    const prefix = '#invite=';
    if (!location.hash.startsWith(prefix)) return;
    const ticket = location.hash.slice(prefix.length);
    history.replaceState(null, '', location.pathname + location.search);
    if (/^[A-Za-z0-9_-]{24}$/.test(ticket)) {
        join(ticket);
    } else {
        status.textContent = '招待リンクを確認するか、PCの招待コードを入力してください。';
    }
}

window.addEventListener('hashchange', openInvitation);
openInvitation();
'''.encode('utf-8')


def private_url(value):
    parts = urlsplit(value.strip())
    if (parts.scheme != 'https' or parts.path not in ('', '/') or parts.query or parts.fragment
            or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}ts\.net(?::8443)?', parts.netloc)):
        raise ValueError('Tailscale ServeのHTTPSアドレスを指定してください。')
    return f'https://{parts.netloc}'


class BrowserSession:
    def __init__(self, origin, capture):
        self.origin = origin
        self.host = urlsplit(origin).netloc
        self.capture = capture
        self.ticket = secrets.token_urlsafe(18)
        self.expires = monotonic() + TICKET_LIFETIME
        self.lock = Lock()
        self.session = None
        self.closed = False
        self.jpeg = None
        self.next_frame = 0

    def invitation_url(self):
        return f'{self.origin}/#invite={self.ticket}'

    def join(self, candidate):
        with self.lock:
            if (self.closed or self.session is not None or monotonic() >= self.expires
                    or not hmac.compare_digest(candidate, self.ticket.encode('ascii'))):
                return None
            self.session = secrets.token_urlsafe(24)
            return self.session

    def frame(self, candidate):
        with self.lock:
            if (self.closed or self.session is None or not hmac.compare_digest(candidate, self.session.encode('ascii'))):
                return None
            if monotonic() >= self.next_frame:
                with self.capture() as picture, io.BytesIO() as buffer:
                    picture.thumbnail((1280, 1280), Image.Resampling.BILINEAR)
                    picture.save(buffer, format='JPEG', quality=72)
                    self.jpeg = buffer.getvalue()
                self.next_frame = monotonic() + .12
            return self.jpeg

    def stop(self):
        with self.lock:
            self.closed = True
            self.ticket = ''
            self.session = self.jpeg = None

    def status(self):
        with self.lock:
            if self.closed:
                return 'closed'
            if self.session is not None:
                return 'active'
            return 'expired' if monotonic() >= self.expires else 'waiting'


class BrowserHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, body=b'', content_type='text/plain; charset=utf-8', cookie=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if cookie is not None:
            self.send_header('Set-Cookie', f'{COOKIE}={cookie}; Path=/; Secure; HttpOnly; SameSite=Strict')
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        session = self.server.session
        if self.headers.get_all('Host') != [session.host]:
            return self.reply(HTTPStatus.NOT_FOUND)
        pages = {'/': (PAGE, 'text/html; charset=utf-8'), '/screen.js': (SCRIPT, 'text/javascript; charset=utf-8'),
                 '/screen.css': (CSS, 'text/css; charset=utf-8')}
        if self.path in pages:
            return self.reply(HTTPStatus.OK, *pages[self.path])
        if self.path != '/frame':
            return self.reply(HTTPStatus.NOT_FOUND)
        matches = re.findall(r'(?:^|;\s*)' + COOKIE + r'=([A-Za-z0-9_-]{32})(?=;|$)', self.headers.get('Cookie', ''))
        if len(matches) != 1:
            return self.reply(HTTPStatus.UNAUTHORIZED)
        try:
            jpeg = session.frame(matches[0].encode('ascii'))
        except (OSError, RuntimeError, ValueError):
            session.stop()
            return self.reply(HTTPStatus.SERVICE_UNAVAILABLE)
        if jpeg is None:
            return self.reply(HTTPStatus.UNAUTHORIZED)
        self.reply(HTTPStatus.OK, jpeg, 'image/jpeg')

    def do_POST(self):
        session = self.server.session
        if (self.path != '/join' or self.headers.get_all('Host') != [session.host]
                or self.headers.get_all('Origin') != [session.origin]):
            return self.reply(HTTPStatus.FORBIDDEN)
        if (self.headers.get('Transfer-Encoding') is not None
                or self.headers.get_all('Content-Length') != ['24']
                or self.headers.get_all('Content-Type') != ['text/plain']):
            return self.reply(HTTPStatus.BAD_REQUEST)
        token = session.join(self.rfile.read(24))
        if token is None:
            return self.reply(HTTPStatus.UNAUTHORIZED)
        self.reply(HTTPStatus.OK, cookie=token)


class BrowserServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, session, port=PORT):
        self.session = session
        self.slots = BoundedSemaphore(6)
        super().__init__(('127.0.0.1', port), BrowserHandler)

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        request.settimeout(3)
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        pass
