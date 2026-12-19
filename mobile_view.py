"""Browser sessions behind a private HTTPS reverse proxy."""

from dataclasses import dataclass
import hashlib
import hmac
import io
import json
import re
import secrets
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Lock
from time import monotonic, time
from urllib.parse import urlsplit

from PIL import Image

from frame_cache import FrameCache
from remote_input import EVENT, MAX_EVENTS, InputSession, decode_batch


PORT = 49436
COOKIE = 'remote_core_view'
REMEMBERED_COOKIE = '__Host-remote_core_device'
REGISTRATION_LIFETIME = 180 * 24 * 60 * 60
TICKET_LIFETIME = 120
QUIET_INPUT = 2
SAVER_QUALITY = (640, 45)
FRAME_BYTES_PER_SECOND = 4096
FRAME_BURST_BYTES = 24 * 1024


@dataclass(frozen=True)
class BrowserRegistration:
    digest: str
    login: str
    expires: int

    def expired(self):
        return time() >= self.expires


def encode_jpeg(image, quality, _lossless):
    # Keep each frame small enough to fit the transport allowance even for noisy images.
    limit = 8 * 1024 if image.width <= 640 and image.height <= 640 else FRAME_BURST_BYTES
    size = image.size
    while True:
        with io.BytesIO() as buffer:
            if size == image.size:
                image.save(buffer, format='JPEG', quality=quality)
            else:
                with image.resize(size, Image.Resampling.BILINEAR) as smaller:
                    smaller.save(buffer, format='JPEG', quality=quality)
            if buffer.tell() <= limit:
                return buffer.getvalue()
        size = tuple(max(1, dimension * 3 // 4) for dimension in size)

PAGE = '''<!doctype html>
<html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Remote Core</title><link rel="stylesheet" href="/screen.css">
<main data-state="ready">
<header class="masthead">
  <div class="identity"><span class="mark" aria-hidden="true">R</span><span>Remote Core</span></div>
  <span class="state" aria-hidden="true" id="connection-state">未接続</span>
</header>
<section class="join-panel" id="join-panel" aria-labelledby="join-title">
  <p class="eyebrow">PCへの接続</p>
  <h1 id="join-title">いつものPCを開く。</h1>
  <p class="intro">接続先のPCで発行された招待コードを使います。すでに登録しているブラウザーは、そのまま接続できます。</p>
  <form id="pair" aria-describedby="invite-note">
    <label for="code">PCの招待コード</label>
    <div class="pair-entry">
      <input id="code" type="password" required maxlength="24" autocomplete="off" autocapitalize="none" spellcheck="false">
      <button type="submit" class="primary">接続する</button>
    </div>
    <p id="invite-note" class="hint">招待コードは2分・1回限り。PCで操作を許可するまでは閲覧のみです。</p>
  </form>
</section>
<p role="status" class="notice" hidden></p>
<section id="viewer" aria-label="共有画面" hidden>
  <div class="view-head">
    <p id="mode-label" class="mode"></p>
    <label id="screens" hidden>画面 <select aria-label="ディスプレイ"></select></label>
  </div>
  <div class="frame"><p id="frame-placeholder">PCの画面を読み込み中…</p>
    <img alt="共有中のPC画面" hidden>
  </div>
  <div id="controls" class="remote-tools" hidden>
    <div class="tools" aria-label="マウス操作">
      <button id="right" type="button" aria-pressed="false">右クリック</button>
      <button data-wheel="1" type="button" aria-label="上にスクロール">↑ 上へ</button>
      <button data-wheel="0" type="button" aria-label="下にスクロール">↓ 下へ</button>
    </div>
    <form id="typing">
      <label for="remote-text">PCに文字を送る</label>
      <div class="typing-entry">
        <input id="remote-text" maxlength="64" autocomplete="off" enterkeyhint="send" placeholder="変換を確定してから送信">
        <button type="submit" class="primary">送信</button>
      </div>
    </form>
    <div class="tools keys" aria-label="基本キー">
      <button data-key="13" type="button">Enter</button><button data-key="8" type="button">Backspace</button>
      <button data-key="9" type="button">Tab</button><button data-key="27" type="button">Esc</button>
    </div>
  </div>
</section>
<footer>Remote Core <span>閲覧のみが既定です</span></footer>
</main><script src="/screen.js" defer></script></html>'''.encode('utf-8')

CSS = b''':root{
 color-scheme:light;--page:#eef2f8;--panel:#fff;--ink:#142239;--muted:#45566d;
 --line:#ccd7e6;--focus:#2e64c6;--blue:#154bb7;--blue-hover:#104094;--studio:#101b2d;
}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.6 system-ui,-apple-system,sans-serif}
main{max-width:1100px;margin:auto;padding:0 max(14px,env(safe-area-inset-right)) max(12px,env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left))}
.masthead{display:flex;justify-content:space-between;align-items:center;gap:12px;min-height:64px;border-bottom:1px solid var(--line)}
.identity{display:flex;align-items:center;gap:9px;font-weight:780;white-space:nowrap;letter-spacing:-.025em}
.mark{display:grid;place-items:center;width:28px;height:28px;color:white;background:var(--blue);border-radius:6px;font-weight:780;font-size:15px}
.state{padding:2px 9px;border:1px solid var(--line);border-radius:4px;background:#fff;font-size:.76rem;font-weight:700;white-space:nowrap}
[data-state=online] .state{border-color:#9ac6ae;color:#185a39;background:#f0f9f3}
[data-state=joining] .state,[data-state=reconnecting] .state{color:#174194;border-color:#adc2e8;background:#f0f5ff}
[data-state=error] .state{color:#8a252a;border-color:#e1bbc0;background:#fff4f5}
.join-panel{max-width:500px;margin:clamp(18px,5vw,54px) auto 12px;padding:clamp(14px,4vw,34px);background:var(--panel);border:1px solid var(--line);border-top:3px solid var(--blue);border-radius:8px;box-shadow:0 10px 28px #20324e0a}
.eyebrow{margin:0;color:var(--blue);font-size:.81rem;font-weight:700;letter-spacing:.08em}
h1{font-size:clamp(1.52rem,5.2vw,2.6rem);line-height:1.25;margin:8px 0 12px;letter-spacing:-.045em}
.intro{color:var(--muted);margin:0 0 16px;font-size:.92rem}
form{display:grid;gap:6px;min-width:0}
label{font-size:.85rem;font-weight:730}
.pair-entry,.typing-entry{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px}
.hint,footer{font-size:.78rem;color:var(--muted)}
.hint{margin:1px 0 0}
input,button,select{min-width:0;min-height:46px;border:1px solid var(--line);border-radius:5px;background:#fff;color:var(--ink);font:inherit;padding:5px 10px}
button{font-size:.84rem;font-weight:730;white-space:nowrap;cursor:pointer;touch-action:manipulation}
.primary{background:var(--blue);border-color:var(--blue);color:white}
button:hover:not(:disabled){border-color:var(--focus);background:#eef4ff}
button.primary:hover:not(:disabled){background:var(--blue-hover);color:white}
button[aria-pressed=true]{background:#dfeaff;color:#173b85;border-color:var(--blue)}
button:disabled,input:disabled{cursor:default;opacity:.67}
:where(input,button,select):focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.notice{max-width:600px;margin:10px auto;padding:7px 10px;background:#fff;border-left:3px solid var(--blue);font-size:.85rem}
[data-state=error] .notice{border-left-color:#a64049}
.view-head{display:flex;justify-content:space-between;flex-wrap:wrap;align-items:center;gap:6px;margin:8px 0}
.mode{margin:0;color:var(--muted);font-size:.83rem;font-weight:700}
#screens{display:flex;align-items:center;gap:6px}
.frame{background:var(--studio);color:#e2ecfc;border:1px solid #273853;border-radius:7px;overflow:hidden}
#frame-placeholder{margin:0;padding:30px 12px;text-align:center;color:#e2ecfc;font-size:.9rem}
img{display:block;width:100%;height:auto;user-select:none;-webkit-user-select:none}
img.control{touch-action:none;cursor:crosshair;-webkit-touch-callout:none}
.remote-tools{display:grid;gap:8px;margin-top:8px}
.tools{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}
.keys{grid-template-columns:repeat(4,minmax(0,1fr))}
.keys button{padding-inline:2px}
footer{display:flex;justify-content:space-between;gap:8px;margin-top:14px;border-top:1px solid var(--line);padding:7px 0}
@media (min-width:750px){.remote-tools{grid-template-columns:1fr 1fr;align-items:end}.keys{grid-column:1}}
[hidden]{display:none!important}'''

SCRIPT = '''
const form = document.querySelector('#pair');
const code = form.querySelector('input');
const button = form.querySelector('button');
const status = document.querySelector('[role=status]');
const shell = document.querySelector('main');
const stateBadge = document.querySelector('#connection-state');
const joinPanel = document.querySelector('#join-panel');
const viewer = document.querySelector('#viewer');
const modeLabel = document.querySelector('#mode-label');
const placeholder = document.querySelector('#frame-placeholder');
const connectionLabels = {
    ready: '未接続', joining: '接続中', online: '接続済み',
    reconnecting: '再接続中', error: '未接続'
};
function updateStatus(state, message = '') {
    shell.dataset.state = state;
    stateBadge.textContent = connectionLabels[state];
    status.textContent = message;
    status.hidden = !message;
}
function notice(message) {
    status.textContent = message;
    status.hidden = !message;
}
const image = document.querySelector('img');
const screens = document.querySelector('#screens');
const selector = screens.querySelector('select');
const controls = document.querySelector('#controls');
const right = document.querySelector('#right');
const typing = document.querySelector('#typing');
let previous;
let generation = 0, rendered = 0, sequence = 0, selected = 0;
let allowed = false, switching = false, sending = false, pointer = null;
let viewTimer, framePending = false, viewing = false, retryDelay = 2000;
const pending = [];
const readDeadlineMs = 8000;

function openReadDeadline() {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), readDeadlineMs);
    return {signal: controller.signal, close: () => clearTimeout(timer)};
}

function available() {
    return allowed && !switching && rendered === generation && rendered > 0;
}

function updateControls() {
    image.classList.toggle('control', available());
    controls.querySelectorAll('button,input').forEach((item) => { item.disabled = !available(); });
}

function post(path, body, epoch = generation) {
    return fetch(path, {method: 'POST', body, keepalive: true,
        headers: {'Content-Type': 'application/octet-stream', 'X-Remote-Generation': String(epoch)}});
}

function scheduleView(delay) {
    clearTimeout(viewTimer);
    if (!document.hidden && viewing && !framePending) viewTimer = setTimeout(view, delay);
}

async function view() {
    if (document.hidden || !viewing || framePending) return;
    framePending = true;
    let delay = 1200;
    const deadline = openReadDeadline();
    try {
        const response = await fetch('/frame', {cache: 'no-store', signal: deadline.signal,
            headers: {'X-Remote-Frame': String(sequence)}});
        if (!response.ok) throw Error();
        const epoch = Number(response.headers.get('X-Remote-Generation'));
        if (epoch !== generation && !switching) throw Error();
        if (!document.hidden && response.status === 200 && epoch === generation && !switching) {
            delay = 700;
            const next = URL.createObjectURL(await response.blob());
            const decoded = new Image();
            decoded.src = next;
            try {
                await decoded.decode();
                if (!document.hidden && epoch === generation && !switching) {
                    image.src = next;
                    image.hidden = false;
                    placeholder.hidden = true;
                    if (rendered !== epoch) updateStatus('online');
                    if (previous) URL.revokeObjectURL(previous);
                    previous = next;
                    rendered = epoch;
                    sequence = Number(response.headers.get('X-Remote-Frame'));
                    updateControls();
                }
            } finally {
                if (previous !== next) URL.revokeObjectURL(next);
            }
        }
    } catch {
        viewing = false;
        image.hidden = true;
        image.removeAttribute('src');
        if (previous) URL.revokeObjectURL(previous);
        previous = undefined;
        rendered = 0;
        pointer = null;
        pending.length = 0;
        controls.hidden = true;
        screens.hidden = true;
        joinPanel.hidden = form.hidden = false;
        viewer.hidden = true;
        placeholder.hidden = false;
        button.disabled = false;
        if (remembered) updateStatus('reconnecting', 'PCへの再接続を試しています。');
        else updateStatus('error', '共有が終了しました。PCで新しい招待コードを発行してください。');
        if (remembered) scheduleReconnect();
    } finally {
        deadline.close();
        framePending = false;
        scheduleView(delay);
    }
}

let remembered = false;
let retryTimer;
function scheduleReconnect() {
    clearTimeout(retryTimer);
    if (!document.hidden && remembered && !viewing) {
        retryTimer = setTimeout(() => connect(null), retryDelay);
        retryDelay = Math.min(retryDelay * 2, 30000);
    }
}

document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
        clearTimeout(viewTimer);
        clearTimeout(retryTimer);
        cancelPointer();
        return;
    }
    if (viewing) scheduleView(0);
    else if (remembered) scheduleReconnect();
});

async function connect(ticket) {
    if (button.disabled) return;
    clearTimeout(retryTimer);
    button.disabled = true;
    if (ticket !== null || remembered) updateStatus(remembered ? 'reconnecting' : 'joining',
        remembered ? '登録済みのPCへ接続しています。' : 'PCへ接続しています。');
    code.value = '';
    const deadline = ticket === null ? openReadDeadline() : null;
    try {
        const response = ticket === null
            ? await fetch('/session', {cache: 'no-store', signal: deadline.signal})
            : await fetch('/join', {method: 'POST', body: ticket,
                headers: {'Content-Type': 'text/plain'}, cache: 'no-store'});
        if (ticket === null && response.status === 401) {
            if (remembered) updateStatus('error', '登録が無効です。PCで共有を開始してください。');
            else updateStatus('ready');
            remembered = false;
            button.disabled = false;
            return;
        }
        if (!response.ok) throw Error();
        const settings = await response.json();
        remembered = Boolean(settings.remembered);
        retryDelay = 2000;
        generation = settings.generation;
        rendered = sequence = 0;
        selected = settings.display;
        allowed = settings.control;
        selector.replaceChildren(...settings.displays.map((name, index) => new Option(name, index)));
        selector.value = selected;
        screens.hidden = settings.displays.length < 2;
        controls.hidden = !allowed;
        updateControls();
        joinPanel.hidden = form.hidden = true;
        viewer.hidden = false;
        placeholder.hidden = false;
        modeLabel.textContent = allowed ? '操作が許可されています' : '閲覧のみ';
        updateStatus('joining', 'PCの画面を待っています。');
        viewing = true;
        scheduleView(0);
    } catch {
        button.disabled = false;
        if (ticket === null && remembered) {
            scheduleReconnect();
        } else {
            updateStatus('error', '接続できませんでした。PCの状態と招待コードを確認してください。');
        }
    } finally {
        deadline?.close();
    }
}

selector.addEventListener('change', async () => {
    const target = Number(selector.value);
    switching = selector.disabled = true;
    pointer = null;
    pending.length = 0;
    updateControls();
    try {
        const result = await post('/display', Uint8Array.of(target));
        if (!result.ok) throw Error();
        generation = (await result.json()).generation;
        selected = target;
        if (rendered !== generation) {
            image.hidden = true;
            placeholder.hidden = false;
        }
    } catch {
        selector.value = selected;
        notice('画面を切り替えられませんでした。');
    } finally {
        switching = selector.disabled = false;
        updateControls();
    }
});

function addEvent(action, x = 0, y = 0) {
    if (!available()) return;
    if (action === 1 && pending.at(-1)?.[0] === 1) pending.pop();
    if (pending.length >= 24) {
        pending.splice(0, pending.length, [8, 0, 0]);
        pointer = null;
    } else {
        pending.push([action, x, y]);
    }
    flushInput();
}

async function flushInput() {
    if (sending || !available() || !pending.length) return;
    sending = true;
    const events = pending.splice(0);
    const data = new DataView(new ArrayBuffer(events.length * 5));
    events.forEach(([action, x, y], index) => {
        data.setUint8(index * 5, action);
        data.setUint16(index * 5 + 1, x);
        data.setUint16(index * 5 + 3, y);
    });
    try {
        const response = await post('/input', data.buffer);
        if (!response.ok && response.status !== 409) throw Error();
    } catch {
        pending.length = 0;
        pointer = null;
        notice('入力を送信できませんでした。');
    } finally {
        sending = false;
        flushInput();
    }
}

function position(event) {
    const bounds = image.getBoundingClientRect();
    const scale = (offset, extent) => Math.round(65535 * Math.max(0, Math.min(1, offset / extent)));
    return [scale(event.clientX - bounds.left, bounds.width), scale(event.clientY - bounds.top, bounds.height)];
}

image.addEventListener('contextmenu', (event) => event.preventDefault());
image.addEventListener('dragstart', (event) => event.preventDefault());
image.addEventListener('pointerdown', (event) => {
    if (!available() || !event.isPrimary || event.button !== 0 || pointer !== null) return;
    const point = position(event);
    if (right.getAttribute('aria-pressed') === 'true') {
        right.setAttribute('aria-pressed', 'false');
        addEvent(4, ...point);
        addEvent(5, ...point);
        return;
    }
    pointer = event.pointerId;
    image.setPointerCapture(pointer);
    addEvent(2, ...point);
});
image.addEventListener('pointermove', (event) => {
    if (event.pointerId === pointer) addEvent(1, ...position(event));
});
image.addEventListener('pointerup', (event) => {
    if (event.pointerId !== pointer) return;
    pointer = null;
    addEvent(3, ...position(event));
});
function cancelPointer() {
    if (pointer === null) return;
    pointer = null;
    addEvent(8);
}
image.addEventListener('pointercancel', cancelPointer);
image.addEventListener('lostpointercapture', cancelPointer);
window.addEventListener('blur', cancelPointer);
right.addEventListener('click', () => right.setAttribute('aria-pressed', right.getAttribute('aria-pressed') !== 'true'));
document.querySelectorAll('[data-wheel]').forEach((item) => item.addEventListener('click', () => addEvent(9, 3, Number(item.dataset.wheel))));
document.querySelectorAll('[data-key]').forEach((item) => item.addEventListener('click', () => {
    const key = Number(item.dataset.key);
    addEvent(6, key);
    addEvent(7, key);
}));
const textField = typing.querySelector('input');
let composing = false, sendingText = false;
textField.addEventListener('compositionstart', () => { composing = true; });
textField.addEventListener('compositionend', () => { composing = false; });
textField.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && (composing || event.isComposing || event.keyCode === 229)) event.preventDefault();
});
typing.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!available() || composing || sendingText || !textField.value) return;
    const text = textField.value;
    sendingText = true;
    try {
        const response = await post('/text', new TextEncoder().encode(text));
        if (!response.ok) throw Error();
        if (textField.value === text) textField.value = '';
        notice('PCに文字を送りました。');
    } catch {
        notice('文字を送信できませんでした。入力は残しています。');
    } finally {
        sendingText = false;
    }
});

form.addEventListener('submit', (event) => {
    event.preventDefault();
    connect(code.value.trim());
});

function openInvitation() {
    const prefix = '#invite=';
    if (!location.hash.startsWith(prefix)) {
        connect(null);
        return;
    }
    const ticket = location.hash.slice(prefix.length);
    history.replaceState(null, '', location.pathname + location.search);
    if (/^[A-Za-z0-9_-]{24}$/.test(ticket)) {
        connect(ticket);
    } else {
        updateStatus('error', '招待リンクを確認するか、PCの招待コードを入力してください。');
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
    def __init__(self, origin, capture, displays, *, initial=0, input_factory=None, validate_layout=None,
                 quality=SAVER_QUALITY, registration=None, register_device=None):
        self.origin = origin
        self.host = urlsplit(origin).netloc
        self.capture = capture
        self.displays = displays
        self.display = initial
        self.input_factory = input_factory
        self.validate_layout = validate_layout
        self.edge, self.quality = quality
        self.ticket = secrets.token_urlsafe(18)
        self.expires = monotonic() + TICKET_LIFETIME
        self.lock = Lock()
        self.capture_lock = Lock()
        self.session = None
        self.registration = registration
        self.register_device = register_device
        self.remembered = registration is not None or register_device is not None
        self.closed = False
        self.jpeg = None
        self.next_frame = 0
        self.frame_bytes = FRAME_BURST_BYTES
        self.budget_updated = monotonic()
        self.generation = secrets.randbelow(900_000_000) + 1 if self.remembered else 1
        self.sequence = 0
        self.cache = FrameCache(encode_jpeg)
        self.capture_generation = 0
        self.inputs = None
        self.last_input = 0

    def invitation_url(self):
        return f'{self.origin}/#invite={self.ticket}'

    def join(self, candidate, login=''):
        with self.lock:
            if (self.closed or self.session is not None or self.registration is not None
                    or monotonic() >= self.expires or (self.remembered and not login)
                    or not hmac.compare_digest(candidate, self.ticket.encode('ascii'))):
                return None
            token = secrets.token_urlsafe(24)
            if self.register_device is not None:
                registration = BrowserRegistration(hashlib.sha256(token.encode('ascii')).hexdigest(),
                                                   login, int(time()) + REGISTRATION_LIFETIME)
                self.register_device(registration)
                self.registration = registration
            else:
                self.session = token
            return token

    def authorized(self, candidate):
        if self.closed or not candidate:
            return False
        if self.registration is not None:
            return (not self.registration.expired()
                    and hmac.compare_digest(hashlib.sha256(candidate).hexdigest(), self.registration.digest))
        return self.session is not None and hmac.compare_digest(candidate, self.session.encode('ascii'))

    def settings(self, candidate):
        with self.lock:
            if not self.authorized(candidate):
                return None
            settings = {'displays': self.displays, 'display': self.display, 'generation': self.generation,
                        'control': self.input_factory is not None}
            if self.remembered:
                settings['remembered'] = True
            return settings

    def frame(self, candidate, known):
        with self.lock:
            if not self.authorized(candidate):
                return None
            generation, display = self.generation, self.display
            due = monotonic() >= self.next_frame
            if due:
                self.next_frame = monotonic() + .075
        if due and self.capture_lock.acquire(blocking=False):
            try:
                if self.capture_generation != generation:
                    self.cache = FrameCache(encode_jpeg)
                    self.capture_generation = generation
                try:
                    with self.capture(display) as picture:
                        picture.thumbnail((self.edge, self.edge), Image.Resampling.BILINEAR)
                        jpeg = self.cache.frame(picture, self.quality)
                except OSError:
                    if self.remembered:
                        with self.lock:
                            self.release_input()
                            if self.jpeg is not None:
                                self.generation += 1
                                self.jpeg = None
                    raise
                with self.lock:
                    if generation == self.generation and not self.closed and jpeg != self.jpeg:
                        self.jpeg = jpeg
                        self.sequence += 1
            finally:
                self.capture_lock.release()
        with self.lock:
            if not self.authorized(candidate):
                return None
            jpeg = self.jpeg if known != self.sequence else None
            if jpeg is not None:
                now = monotonic()
                self.frame_bytes = min(FRAME_BURST_BYTES,
                                       self.frame_bytes + (now - self.budget_updated) * FRAME_BYTES_PER_SECOND)
                self.budget_updated = now
                if len(jpeg) <= self.frame_bytes:
                    self.frame_bytes -= len(jpeg)
                else:
                    jpeg = None
            return self.generation, self.sequence, jpeg

    def select_display(self, candidate, index):
        with self.lock:
            if not self.authorized(candidate):
                raise PermissionError
            if not 0 <= index < len(self.displays):
                raise ValueError('画面番号が範囲外です。')
            if index != self.display:
                self.release_input()
                self.inputs = None
                self.display = index
                self.generation += 1
                self.jpeg = None
                self.next_frame = 0
            return self.generation

    def input(self, candidate, generation, *, events=None, text=None):
        with self.lock:
            if not self.authorized(candidate) or self.input_factory is None:
                raise PermissionError
            if generation != self.generation or self.jpeg is None:
                raise LookupError
            if self.validate_layout is not None:
                self.validate_layout()
            if self.inputs is None:
                self.inputs = InputSession(self.input_factory(self.display))
            self.last_input = monotonic()
            if text is not None:
                self.release_input()
                self.inputs.backend.text(text)
            else:
                for event in events:
                    self.inputs.handle(*event)

    def release_input(self):
        if self.inputs is not None:
            self.inputs.release()

    def stop(self):
        with self.lock:
            self.closed = True
            self.ticket = ''
            self.session = self.jpeg = None
            try:
                self.release_input()
            except OSError:
                pass

    def status(self):
        with self.lock:
            if self.closed:
                return 'closed'
            if self.session is not None or self.registration is not None:
                if monotonic() - self.last_input >= QUIET_INPUT:
                    try:
                        self.release_input()
                    except OSError:
                        self.closed = True
                        return 'closed'
                return 'expired' if self.registration and self.registration.expired() else 'active'
            return 'expired' if monotonic() >= self.expires else 'waiting'


class BrowserHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, body=b'', content_type='text/plain; charset=utf-8', cookie=None, frame_info=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if cookie is not None:
            self.send_header('Set-Cookie', cookie)
        if frame_info is not None:
            generation, sequence = frame_info
            self.send_header('X-Remote-Generation', str(generation))
            self.send_header('X-Remote-Frame', str(sequence))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def credential(self):
        session = self.server.session
        name = COOKIE
        if session.remembered:
            if session.registration is None or self.tailscale_login() != session.registration.login:
                return b''
            name = REMEMBERED_COOKIE
        matches = re.findall(r'(?:^|;\s*)' + name + r'=([A-Za-z0-9_-]{32})(?=;|$)',
                             '; '.join(self.headers.get_all('Cookie') or []))
        return matches[0].encode('ascii') if len(matches) == 1 else b''

    def tailscale_login(self):
        values = self.headers.get_all('Tailscale-User-Login') or []
        return values[0] if len(values) == 1 and re.fullmatch(r'[!-~]{1,512}', values[0]) else ''

    def number(self, header):
        values = self.headers.get_all(header) or []
        return int(values[0]) if len(values) == 1 and re.fullmatch(r'[0-9]{1,9}', values[0]) else -1

    def do_GET(self):
        session = self.server.session
        if self.headers.get_all('Host') != [session.host]:
            return self.reply(HTTPStatus.NOT_FOUND)
        pages = {'/': (PAGE, 'text/html; charset=utf-8'), '/screen.js': (SCRIPT, 'text/javascript; charset=utf-8'),
                 '/screen.css': (CSS, 'text/css; charset=utf-8')}
        if self.path in pages:
            return self.reply(HTTPStatus.OK, *pages[self.path])
        if self.path == '/session':
            return self.reply_settings(session.settings(self.credential()))
        if self.path != '/frame':
            return self.reply(HTTPStatus.NOT_FOUND)
        try:
            frame = session.frame(self.credential(), self.number('X-Remote-Frame'))
        except OSError:
            if not session.remembered:
                session.stop()
            return self.reply(HTTPStatus.SERVICE_UNAVAILABLE)
        except (RuntimeError, ValueError):
            session.stop()
            return self.reply(HTTPStatus.SERVICE_UNAVAILABLE)
        if frame is None:
            return self.reply(HTTPStatus.UNAUTHORIZED)
        generation, sequence, jpeg = frame
        if jpeg is None:
            return self.reply(HTTPStatus.NO_CONTENT, frame_info=(generation, sequence))
        self.reply(HTTPStatus.OK, jpeg, 'image/jpeg', frame_info=(generation, sequence))

    def do_POST(self):
        session = self.server.session
        if (self.headers.get_all('Host') != [session.host]
                or self.headers.get_all('Origin') != [session.origin]):
            return self.reply(HTTPStatus.FORBIDDEN)
        routes = {'/join': ('text/plain', 24, 24), '/display': ('application/octet-stream', 1, 1),
                  '/input': ('application/octet-stream', EVENT.size, EVENT.size * MAX_EVENTS),
                  '/text': ('application/octet-stream', 1, 256)}
        if self.path not in routes:
            return self.reply(HTTPStatus.NOT_FOUND)
        content_type, minimum, maximum = routes[self.path]
        length = self.number('Content-Length')
        if (self.headers.get('Transfer-Encoding') is not None
                or not minimum <= length <= maximum
                or self.headers.get_all('Content-Type') != [content_type]):
            return self.reply(HTTPStatus.BAD_REQUEST)
        body = self.rfile.read(length)
        if len(body) != length:
            return self.reply(HTTPStatus.BAD_REQUEST)
        if self.path == '/join':
            try:
                token = session.join(body, self.tailscale_login())
            except OSError:
                return self.reply(HTTPStatus.SERVICE_UNAVAILABLE)
            if token is None:
                return self.reply(HTTPStatus.UNAUTHORIZED)
            cookie = f'{COOKIE}={token}; Path=/; Secure; HttpOnly; SameSite=Strict'
            if session.remembered:
                cookie = (f'{REMEMBERED_COOKIE}={token}; Path=/; Secure; HttpOnly; SameSite=Strict; '
                          f'Max-Age={REGISTRATION_LIFETIME}')
            return self.reply_settings(session.settings(token.encode('ascii')), cookie)
        credential = self.credential()
        generation = self.number('X-Remote-Generation')
        try:
            if self.path == '/display':
                generation = session.select_display(credential, body[0])
                return self.reply(HTTPStatus.OK, json.dumps({'generation': generation}).encode(), 'application/json')
            if self.path == '/input':
                session.input(credential, generation, events=decode_batch(body))
            else:
                value = body.decode('utf-8')
                if len(value) > 64 or not value.isprintable():
                    return self.reply(HTTPStatus.BAD_REQUEST)
                session.input(credential, generation, text=value)
        except PermissionError:
            return self.reply(HTTPStatus.FORBIDDEN)
        except LookupError:
            return self.reply(HTTPStatus.CONFLICT)
        except ValueError:
            return self.reply(HTTPStatus.BAD_REQUEST)
        except (OSError, RuntimeError):
            session.stop()
            return self.reply(HTTPStatus.SERVICE_UNAVAILABLE)
        self.reply(HTTPStatus.NO_CONTENT)

    def reply_settings(self, settings, cookie=None):
        if settings is None:
            return self.reply(HTTPStatus.UNAUTHORIZED)
        return self.reply(HTTPStatus.OK, json.dumps(settings).encode(), 'application/json', cookie=cookie)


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
