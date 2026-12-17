"""Consented, encrypted Windows screen viewing over a trusted local network."""

import argparse
from collections import deque
from contextlib import ExitStack
import ctypes
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from importlib.util import find_spec
import io
import ipaddress
import queue
import secrets
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from PIL import Image, ImageGrab, ImageTk

from audio import AUDIO_MARKER, AudioPacket, SpeakerCapture, SpeakerPlayback
from displays import capture_display, list_displays, virtual_bounds
from frame_cache import FrameCache
from invitation import create_invitation, lan_address, parse_pairing
from point import map_point
from metrics import summarize_delivery
from metrics_log import MetricsLog
from native_engine import launch_verified as launch_native_engine
from quality import AdaptiveQuality
from remote_input import (EVENT, MAX_EVENTS, KEY_DOWN, KEY_UP, LEFT_DOWN, LEFT_UP, MOVE,
                          RELEASE, RIGHT_DOWN, RIGHT_UP, WHEEL, InputBuffer, InputSession, WindowsInput,
                          decode_batch, virtual_key)
from relay import RelayEndpoint, load_key, token
from rustdesk_launcher import launch as launch_rustdesk
from transfer import FILE_MARKER, MAX_FILE, read_offer, receive_file, send_file
from video_stream import VIDEO_MARKER, VIDEO_OFFER, VideoDecoder, VideoTrack


from ui_theme import VIEWPORT, configure


PORT = 49435
TICKET_LIFETIME = 120
MAX_FRAME = 8 * 1024 * 1024
FRAME = struct.Struct('!I')
POINT = struct.Struct('!HH')


def receive_exact(stream, length):
    payload = bytearray()
    while len(payload) < length:
        chunk = stream.recv(length - len(payload))
        if not chunk:
            raise EOFError('接続が終了しました。')
        payload.extend(chunk)
    return bytes(payload)


def await_destination(messages, stopped, name, size):
    ready = threading.Event()
    target = []
    messages.put((name, size, ready, target))
    deadline = time.monotonic() + 24
    while not stopped.is_set() and time.monotonic() < deadline:
        if ready.wait(.1):
            return target[0] if target else None
    ready.set()
    return None


def choose_destination(root, stopped, message):
    name, size, ready, target = message
    try:
        if not stopped.is_set() and not ready.is_set():
            path = filedialog.asksaveasfilename(parent=root, initialfile=name,
                                                title=f'受信ファイルの保存先を選ぶ ({size:,} bytes)')
            if path and not stopped.is_set() and not ready.is_set():
                target.append(path)
    finally:
        ready.set()


def pick_upload(root, stopped, offers):
    selected = filedialog.askopenfilename(parent=root, title='送るファイル')
    if not selected or stopped.is_set():
        return
    path = Path(selected)
    try:
        if path.stat().st_size > MAX_FILE:
            raise ValueError('送れるファイルは32 MiBまでです。')
        offers.put_nowait(path)
    except queue.Full:
        messagebox.showinfo('ファイル送信', '送信待ちのファイルがあります。', parent=root)
    except (OSError, ValueError) as exc:
        messagebox.showerror('ファイル送信', str(exc), parent=root)


def accept_upload(connection, stopped, file_offer, file_result):
    name, size = read_offer(connection, receive_exact)
    target = file_offer(name, size) if file_offer is not None else None
    if not target or stopped.is_set():
        connection.sendall(b'N')
    elif receive_file(connection, receive_exact, target, size, stopped) and file_result:
        file_result('ファイルを保存しました')


def create_tls(directory):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    identity = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Remote Core')])
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(identity).issuer_name(identity)
                   .public_key(private.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
                   .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                   .sign(private, hashes.SHA256()))
    cert = Path(directory) / 'desk-cert.pem'
    key = Path(directory) / 'desk-key.pem'
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        key.write_bytes(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
        context.load_cert_chain(cert, key)
    finally:
        key.unlink(missing_ok=True)
        cert.unlink(missing_ok=True)
    return context, certificate.fingerprint(hashes.SHA256()).hex()


def encode_image(image, preset, lossless=False):
    width, quality, _fps = preset
    if max(image.size) > width:
        image = image.copy()
        image.thumbnail((width, width), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    if image.mode != 'RGB':
        image = image.convert('RGB')
    if lossless:
        image.save(buffer, 'PNG', compress_level=1)
    else:
        image.save(buffer, 'JPEG', quality=quality)
    payload = buffer.getvalue()
    if len(payload) > MAX_FRAME:
        raise ValueError('フレームが上限を超えました。')
    return payload


def serve(address, port, ticket, context, stopped, notify, capture=ImageGrab.grab,
          click=None, allow_same_host=False, input_factory=None, report_delivery=None, lossless=False,
          offers=None, report_file=None, ready=None, resume_window=0, file_offer=None, relay=None,
          audio_factory=None, audio_status=None, video=False):
    with ExitStack() as cleanup_listener:
        if relay is None:
            listener = cleanup_listener.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((address, port))
            listener.listen(2)
            listener.settimeout(.2)
            if ready is not None:
                ready(listener.getsockname()[1])
        expiry = time.monotonic() + TICKET_LIFETIME
        secret = ticket
        paired_peer = None
        while not stopped.is_set() and time.monotonic() < expiry:
            try:
                raw, peer = (listener.accept() if relay is None else relay.connect(b'H', stopped, expiry))
            except socket.timeout:
                continue
            except (EOFError, ConnectionError):
                stopped.wait(.25)
                continue
            with raw:
                raw.settimeout(2)
                try:
                    connection = context.wrap_socket(raw, server_side=True)
                except OSError:
                    continue
                with connection, ExitStack() as cleanup:
                    try:
                        candidate = receive_exact(connection, len(ticket))
                        if (not hmac.compare_digest(candidate, secret) or time.monotonic() >= expiry
                                or (paired_peer is not None and peer[0] != paired_peer)):
                            connection.sendall(b'0')
                            continue
                    except (OSError, EOFError):
                        continue
                    if stopped.is_set():
                        return
                    local_peer_address = address if relay is None else peer[1]
                    peer_can_control = allow_same_host or peer[0] != local_peer_address
                    inputs = InputSession(input_factory()) if peer_can_control and input_factory else None
                    if inputs is not None:
                        cleanup.callback(inputs.release)
                    can_click = click is not None and peer_can_control
                    mode = b'I' if inputs is not None else (b'M' if can_click else b'V')
                    if resume_window:
                        secret = secrets.token_hex(len(ticket) // 2).encode('ascii')
                        paired_peer = peer[0]
                        connection.sendall(b'R' + mode + secret)
                    else:
                        connection.sendall(mode)
                    scope = '操作許可' if mode != b'V' else '閲覧のみ'
                    notify(f'{peer[0]} に画面を共有中 · {scope}')
                    audio = None
                    if peer_can_control and audio_factory is not None:
                        try:
                            audio = cleanup.enter_context(audio_factory())
                        except (OSError, LookupError, RuntimeError, ValueError) as exc:
                            if audio_status is not None:
                                audio_status(f'音声共有を開始できません · {exc}')
                    try:
                        send_frames(connection, stopped, capture, lossless, inputs, click if can_click else None,
                                    offers, report_delivery, report_file, file_offer, audio, video)
                    except (EOFError, ConnectionError, socket.timeout, ssl.SSLEOFError):
                        if not resume_window or stopped.is_set():
                            return
                        expiry = time.monotonic() + resume_window
                        notify('接続が途切れました · 再接続待ち')
                    else:
                        return


def send_frames(connection, stopped, capture, lossless, inputs, click, offers, report_delivery,
                report_file, file_offer, audio, video=False):
    quality = AdaptiveQuality()
    capture_cache = FrameCache(encode_image)
    video_track = None
    if video:
        connection.sendall(FRAME.pack(VIDEO_OFFER))
        choice = receive_exact(connection, 1)
        if choice == b'H':
            video_track = VideoTrack()
        elif choice == b'Q':
            return
        elif choice != b'J':
            raise ValueError('動画モードの応答が不正です。')
    previous_payload = None
    deliveries = deque(maxlen=120)
    last_report = time.monotonic()
    while not stopped.is_set():
        if offers is not None:
            try:
                path = offers.get_nowait()
            except queue.Empty:
                path = None
            if path is not None:
                if inputs is not None:
                    inputs.release()
                accepted = send_file(connection, FRAME.pack(FILE_MARKER), path, stopped)
                if report_file is not None:
                    report_file('ファイル送信完了' if accepted else 'ファイルが受け取られませんでした')
        start = time.monotonic()
        preset = quality.preset
        picture = capture()
        payload = video_track.encode(picture, preset) if video_track is not None else capture_cache.frame(picture, preset, lossless)
        if stopped.is_set():
            return
        if audio is not None:
            for packet in audio.take():
                connection.sendall(FRAME.pack(AUDIO_MARKER) + packet.encode())
        if video_track is not None:
            connection.sendall(FRAME.pack(VIDEO_MARKER) + payload)
        elif payload == previous_payload:
            connection.sendall(FRAME.pack(0))
        else:
            connection.sendall(FRAME.pack(len(payload)) + payload)
            previous_payload = payload
        reply = receive_exact(connection, 1)
        if reply == b'Q':
            return
        if reply == b'F':
            if inputs is not None:
                inputs.release()
            accept_upload(connection, stopped, file_offer, report_file)
            continue
        if reply == b'C' and click is not None:
            point = POINT.unpack(receive_exact(connection, POINT.size))
            if not stopped.is_set():
                click(*point)
        elif reply == b'I' and inputs is not None:
            count = receive_exact(connection, 1)[0]
            if not 0 < count <= MAX_EVENTS:
                raise ValueError('入力件数が不正です。')
            for event in decode_batch(receive_exact(connection, count * EVENT.size)):
                if stopped.is_set():
                    break
                inputs.handle(*event)
        elif reply != b'1':
            raise ValueError('フレーム確認が不正です。')
        elapsed = time.monotonic() - start
        quality.observe(elapsed)
        if report_delivery is not None:
            deliveries.append(elapsed * 1000)
            if time.monotonic() - last_report >= 1:
                p50, p95 = summarize_delivery(deliveries)
                report_delivery(p50, p95, len(deliveries))
                last_report = time.monotonic()
        stopped.wait(max(0, 1 / preset[2] - elapsed))


def frames(address, port, ticket, fingerprint, stopped, clicks=None, connected=None, controls=None,
           file_offer=None, file_result=None, resume_ticket=None, offers=None, relay=None,
           playback_factory=None, audio_status=None):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # Verify the user-supplied certificate fingerprint before sending the ticket.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    raw = (socket.create_connection((address, port), timeout=2) if relay is None
           else relay.connect(b'V', stopped, time.monotonic() + 8)[0])
    with raw:
        with context.wrap_socket(raw, server_hostname=address) as connection, ExitStack() as cleanup:
            cert = connection.getpeercert(binary_form=True)
            actual = hashlib.sha256(cert).hexdigest()
            if not hmac.compare_digest(actual, fingerprint):
                raise ValueError('証明書の指紋が一致しません。接続を中止しました。')
            connection.sendall(ticket)
            mode = receive_exact(connection, 1)
            if mode == b'R':
                mode = receive_exact(connection, 1)
                new_ticket = receive_exact(connection, len(ticket))
                if resume_ticket is not None:
                    resume_ticket(new_ticket)
            if mode not in (b'V', b'M', b'I'):
                raise ValueError('共有コードが違うか、期限切れです。')
            if connected is not None:
                connected((mode == b'I' and controls is not None) or (mode == b'M' and clicks is not None))

            def acknowledge():
                if offers is not None and not stopped.is_set():
                    try:
                        path = offers.get_nowait()
                    except queue.Empty:
                        path = None
                    if path is not None:
                        if controls is not None:
                            controls.clear()
                        accepted = send_file(connection, b'F', path, stopped)
                        if file_result is not None:
                            file_result('ファイル送信完了' if accepted else 'ファイルが受け取られませんでした')
                        return
                if mode == b'I' and controls is not None and not stopped.is_set():
                    events = controls.take()
                    if events:
                        connection.sendall(b'I' + bytes([len(events)]) + b''.join(EVENT.pack(*event) for event in events))
                        return
                point = None
                if mode == b'M' and clicks is not None and not stopped.is_set():
                    try:
                        point = clicks.get_nowait()
                    except queue.Empty:
                        pass
                connection.sendall(b'C' + POINT.pack(*point) if point is not None else b'1')

            seen_frame = False
            audio = None
            decoder = None
            offered_video = False
            while not stopped.is_set():
                length, = FRAME.unpack(receive_exact(connection, FRAME.size))
                if length == VIDEO_OFFER and not (offered_video or seen_frame):
                    offered_video = True
                    if stopped.is_set():
                        connection.sendall(b'Q')
                        return
                    try:
                        decoder = VideoDecoder()
                    except ImportError:
                        connection.sendall(b'J')
                    else:
                        connection.sendall(b'H')
                    continue
                if length == VIDEO_MARKER:
                    if decoder is None:
                        raise ValueError('合意していない動画形式です。')
                    decoded, encoded_bytes = decoder.read(connection, receive_exact)
                    acknowledge()
                    seen_frame = True
                    yield decoded, encoded_bytes
                    continue
                if length == AUDIO_MARKER:
                    packet = AudioPacket.read(connection, receive_exact)
                    if audio is None and playback_factory is not None:
                        try:
                            audio = cleanup.enter_context(playback_factory(packet))
                        except (OSError, LookupError, RuntimeError, ValueError) as exc:
                            if audio_status is not None:
                                audio_status(f'音声を再生できません · {exc}')
                            playback_factory = None
                    if audio is not None:
                        audio.put(packet)
                    continue
                if length == FILE_MARKER:
                    accept_upload(connection, stopped, file_offer, file_result)
                    continue
                if length == 0 and seen_frame:
                    acknowledge()
                    continue
                if not 0 < length <= MAX_FRAME:
                    raise ValueError('不正なフレームサイズです。')
                payload = receive_exact(connection, length)
                with Image.open(io.BytesIO(payload), formats=['JPEG', 'PNG']) as image:
                    if not (0 < image.width <= 1600 and 0 < image.height <= 1600):
                        raise ValueError('不正な画像サイズです。')
                    decoded = image.copy()
                acknowledge()
                seen_frame = True
                yield decoded, length
            try:
                connection.sendall(b'Q')
            except OSError:
                pass


def run_host(address, port, relay=None, metrics_log=None, native_manifest=None):
    root = tk.Tk()
    configure(root)
    root.title('Remote Core · 画面を共有')
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=20)
    panel.grid(sticky='nsew')
    endpoint = f'{address}:{port}' if relay is None else f'リレー {relay.address[0]}:{relay.address[1]}'
    ttk.Label(panel, text='画面の共有', style='Brand.TLabel').grid(sticky='w')
    ttk.Label(panel, text=f'接続先のアドレス  {endpoint}', style='Muted.TLabel').grid(sticky='w')
    status = tk.StringVar(value='共有していません')
    ttk.Label(panel, textvariable=status).grid(sticky='w', pady=(8, 0))
    delivery = tk.StringVar()
    ttk.Label(panel, textvariable=delivery).grid(sticky='w')
    displays = list_displays()
    monitor_row = ttk.Frame(panel)
    monitor_row.grid(sticky='ew', pady=(6, 0))
    ttk.Label(monitor_row, text='共有する画面').pack(side='left', padx=(0, 8))
    monitor = ttk.Combobox(monitor_row, values=[display.label for display in displays], state='readonly', width=30)
    monitor.pack(side='left')
    monitor.current(0)

    def refresh_displays():
        nonlocal displays
        try:
            displays = list_displays()
        except OSError as exc:
            messagebox.showerror('ディスプレイ', str(exc), parent=root)
            return
        monitor.configure(values=[display.label for display in displays])
        monitor.current(0)

    refresh = ttk.Button(monitor_row, text='再検出', command=refresh_displays)
    refresh.pack(side='left', padx=(8, 0))
    ttk.Label(monitor_row, text='画質').pack(side='left', padx=(12, 6))
    profiles = ['自動（JPEG）', '文字優先（PNG）']
    if find_spec('av') is not None:
        profiles.append('動画優先（H.264）')
    profile = ttk.Combobox(monitor_row, values=profiles,
                           width=18, state='readonly')
    profile.pack(side='left')
    profile.current(0)
    link = tk.StringVar()
    invite_row = ttk.Frame(panel)
    invite_row.grid(sticky='ew', pady=8)
    invite_row.columnconfigure(0, weight=1)
    ttk.Entry(invite_row, textvariable=link, width=75, state='readonly').grid(row=0, column=0, sticky='ew')

    def copy_invitation():
        if link.get():
            try:
                root.clipboard_clear()
                root.clipboard_append(link.get())
            except tk.TclError:
                status.set('コピーできませんでした。コードを選んでコピーしてください。')
            else:
                status.set('コピーしました · 接続相手に渡してください')

    copy_button = ttk.Button(invite_row, text='コピー', command=copy_invitation, state='disabled')
    copy_button.grid(row=0, column=1, padx=(8, 0))
    allow_click = tk.BooleanVar(value=False)
    click_option = ttk.Checkbutton(panel, text='接続相手にマウスとキー操作を許可', variable=allow_click)
    click_option.grid(sticky='w', pady=(0, 8))
    share_audio = tk.BooleanVar(value=False)
    audio_option = ttk.Checkbutton(panel, text='スピーカー音声も共有（実験的）', variable=share_audio)
    audio_option.grid(sticky='w', pady=(0, 8))
    local_only = relay is None and ipaddress.ip_address(address).is_loopback
    if local_only:
        click_option.state(['disabled'])
        audio_option.state(['disabled'])
    messages = queue.SimpleQueue()
    offers = queue.Queue(maxsize=1)
    stopped = threading.Event()
    worker = None
    closing = False
    after_id = None

    def start():
        nonlocal worker
        mouse = allow_click.get() and not local_only
        audio_enabled = share_audio.get() and not local_only
        selected = displays[monitor.current()]
        desktop = virtual_bounds(displays)
        lossless = profile.current() == 1
        video = profile.current() == 2
        if video:
            try:
                VideoTrack()
            except ImportError:
                messagebox.showerror('動画モード', '動画モードにはPyAVが必要です。', parent=root)
                return
        description = f'{selected.label} を共有します。'
        if mouse:
            description += '\n接続相手によるマウスとキー操作も許可します。'
        if audio_enabled:
            description += '\nスピーカーから再生される音声も共有します。'
        if not messagebox.askyesno('画面共有の開始', description + '\n開始しますか？', parent=root):
            return
        stopped.clear()
        try:
            offers.get_nowait()
        except queue.Empty:
            pass
        click_option.state(['disabled'])
        audio_option.state(['disabled'])
        monitor.state(['disabled'])
        refresh.state(['disabled'])
        profile.state(['disabled'])
        start_button.state(['disabled'])
        stop_button.state(['!disabled'])
        status.set('共有コードを準備中…')

        def report_delivery(p50, p95, n):
            messages.put(('delivery', f'配信処理 {p50:.1f} ms / P95 {p95:.1f} ms · {n} 件'))
            if metrics_log is not None:
                metrics_log.add(round(p50, 2), round(p95, 2), n)

        def run():
            try:
                with tempfile.TemporaryDirectory(prefix='remote-core-') as directory:
                    context, fingerprint = create_tls(directory)
                    ticket = secrets.token_hex(16)
                    if relay is not None:
                        messages.put(('ready', f'{ticket}.{fingerprint}'))
                    serve(address, port, ticket.encode('ascii'), context, stopped,
                          lambda value: messages.put(('live', value)),
                          capture=lambda: capture_display(selected, desktop),
                          input_factory=(lambda: WindowsInput(selected.bounds, desktop)) if mouse else None,
                          lossless=lossless,
                          video=video,
                          offers=offers, report_file=lambda text: messages.put(('file', text)),
                          resume_window=15,
                          file_offer=lambda name, size: await_destination(messages, stopped, name, size),
                          relay=relay,
                          audio_factory=SpeakerCapture if audio_enabled else None,
                          audio_status=lambda text: messages.put(('audio', text)),
                          ready=lambda live_port: messages.put(
                              ('ready', create_invitation(address, live_port, ticket, fingerprint))),
                          report_delivery=report_delivery)
            except Exception as exc:
                if not stopped.is_set():
                    messages.put(('status', f'共有を終了しました · {exc}'))
            finally:
                messages.put(('done', ''))

        worker = threading.Thread(target=run, daemon=True)
        worker.start()

    def stop():
        stopped.set()
        status.set('共有を停止中…')
        delivery.set('')
        link.set('')
        copy_button.state(['disabled'])
        stop_button.state(['disabled'])
        send_button.state(['disabled'])

    def close():
        nonlocal closing
        closing = True
        if worker is None or not worker.is_alive():
            root.destroy()
        else:
            stop()

    def poll():
        nonlocal after_id
        while not messages.empty():
            message = messages.get_nowait()
            if len(message) == 4:
                choose_destination(root, stopped, message)
                continue
            kind, value = message
            if kind == 'ready' and not stopped.is_set():
                link.set(value)
                copy_button.state(['!disabled'])
                status.set('接続待ち · 共有コードの有効期限は2分')
            elif kind in ('status', 'live') and not stopped.is_set():
                status.set(value)
                link.set('')
                copy_button.state(['disabled'])
                if kind == 'live':
                    send_button.state(['disabled'] if value.endswith('再接続待ち') else ['!disabled'])
            elif kind == 'file' and not stopped.is_set():
                messagebox.showinfo('ファイル送信', value, parent=root)
            elif kind == 'audio' and not stopped.is_set():
                messagebox.showwarning('音声共有', value, parent=root)
            elif kind == 'delivery' and not stopped.is_set():
                delivery.set(value)
            elif kind == 'done':
                if closing:
                    root.destroy()
                    return
                link.set('')
                copy_button.state(['disabled'])
                delivery.set('')
                if not status.get().startswith('共有を終了しました ·'):
                    status.set('共有していません')
                start_button.state(['!disabled'])
                stop_button.state(['disabled'])
                send_button.state(['disabled'])
                monitor.state(['!disabled'])
                refresh.state(['!disabled'])
                profile.state(['!disabled'])
                allow_click.set(False)
                share_audio.set(False)
                if not local_only:
                    click_option.state(['!disabled'])
                    audio_option.state(['!disabled'])
        after_id = root.after(50, poll)

    start_button = ttk.Button(panel, text='共有する', style='Primary.TButton', command=start)
    start_button.grid(row=7, column=0, sticky='w')
    stop_button = ttk.Button(panel, text='共有を停止', command=stop, state='disabled')
    stop_button.grid(row=7, column=0, sticky='e')
    send_button = ttk.Button(panel, text='ファイルを送る', state='disabled',
                             command=lambda: pick_upload(root, stopped, offers))
    send_button.grid(row=8, column=0, sticky='w', pady=(6, 0))
    if native_manifest is not None:
        def native_host():
            try:
                launch_native_engine(native_manifest)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                messagebox.showerror('互換エンジン', str(exc), parent=root)

        ttk.Button(panel, text='RustDesk互換エンジンを開く', command=native_host).grid(row=9, sticky='w', pady=(6, 0))
    root.protocol('WM_DELETE_WINDOW', close)
    root.bind('<Destroy>', lambda event: root.after_cancel(after_id) if event.widget is root and after_id else None)
    after_id = root.after(50, poll)
    root.mainloop()


def run_view(initial_address, port, relay=None, metrics_log=None, native_manifest=None):
    root = tk.Tk()
    configure(root)
    root.title('Remote Core · 画面を見る')
    root.geometry('1050x700')
    root.columnconfigure(0, weight=1)
    root.rowconfigure(2, weight=1)
    bar = ttk.Frame(root, padding=12)
    bar.grid(sticky='ew')
    bar.columnconfigure(3, weight=1)
    address = tk.StringVar(value=initial_address if relay is None else relay.address[0])
    code = tk.StringVar()
    status = tk.StringVar(value='未接続')
    listen_audio = tk.BooleanVar(value=False)
    ttk.Label(bar, text='アドレス' if relay is None else 'リレー').grid(row=0, column=0, padx=(0, 6))
    ttk.Entry(bar, textvariable=address, width=17, state='normal' if relay is None else 'readonly').grid(
        row=0, column=1, padx=(0, 12))
    ttk.Label(bar, text='招待コード' if relay is None else '共有コード').grid(row=0, column=2, padx=(0, 6))
    code_entry = ttk.Entry(bar, textvariable=code, show='•')
    code_entry.grid(row=0, column=3, sticky='ew')
    ttk.Label(root, textvariable=status, style='Status.TLabel').grid(row=1, sticky='ew')
    canvas = tk.Label(root, text='招待コードを入力して接続', background=VIEWPORT, foreground='#D9E6F7',
                      font=('TkDefaultFont', 13), borderwidth=0, padx=0, pady=0, takefocus=True)
    canvas.grid(row=2, sticky='nsew')
    latest = queue.Queue(maxsize=1)
    controls = InputBuffer()
    offers = queue.Queue(maxsize=1)
    messages = queue.SimpleQueue()
    stopped = threading.Event()
    shown = 0
    received_bytes = 0
    tick = time.monotonic()
    has_connected = False
    can_click = False
    image_rect = None
    current_frame = None
    last_point = None
    pressed_keys = {}
    after_id = None
    closing = False

    def start():
        nonlocal shown, received_bytes, tick, has_connected, can_click, image_rect, current_frame, last_point
        try:
            if relay is not None and code.get().strip().startswith('RC1 '):
                raise ValueError('Direct invitation cannot be used in relay mode')
            pairing = parse_pairing(code.get(), address.get().strip() if relay is None else '127.0.0.1', port)
        except ValueError:
            status.set('招待コード、またはアドレスと共有コードを確認してください。')
            return
        endpoint = pairing.address if relay is None else relay.address[0]
        endpoint_port = pairing.port
        if relay is None:
            address.set(endpoint)
        code.set('')
        stopped.clear()
        playback = SpeakerPlayback if listen_audio.get() else None
        audio_option.state(['disabled'])
        shown = received_bytes = 0
        has_connected = False
        can_click = False
        image_rect = None
        current_frame = None
        last_point = None
        pressed_keys.clear()
        controls.clear()
        for pending in (offers, latest):
            try:
                pending.get_nowait()
            except queue.Empty:
                pass
        tick = time.monotonic()
        start_button.state(['disabled'])
        stop_button.state(['!disabled'])
        status.set('接続中…')

        def run():
            credential = pairing.ticket
            resume_deadline = None
            paired = False

            def update_ticket(new_ticket):
                nonlocal credential, paired, resume_deadline
                credential, paired, resume_deadline = new_ticket, True, None

            try:
                while not stopped.is_set():
                    try:
                        for item in frames(endpoint, endpoint_port, credential, pairing.fingerprint, stopped,
                                           connected=messages.put, controls=controls,
                                           file_offer=lambda name, size: await_destination(messages, stopped, name, size),
                                           file_result=messages.put, resume_ticket=update_ticket, offers=offers,
                                           relay=relay, playback_factory=playback, audio_status=messages.put):
                            if latest.full():
                                try:
                                    latest.get_nowait()
                                except queue.Empty:
                                    pass
                            latest.put_nowait(item)
                        break
                    except (EOFError, ConnectionError, socket.timeout, ssl.SSLEOFError):
                        if not paired:
                            raise
                        if resume_deadline is None:
                            resume_deadline = time.monotonic() + 12
                            messages.put(False)
                            messages.put('接続が途切れました · 再接続中…')
                        if time.monotonic() >= resume_deadline:
                            raise
                        controls.clear()
                        stopped.wait(.35)
            except (OSError, EOFError, ValueError) as exc:
                if not stopped.is_set():
                    messages.put(f'接続終了 · {exc}')
            finally:
                messages.put(None)

        threading.Thread(target=run, daemon=True).start()

    def stop():
        stopped.set()
        stop_button.state(['disabled'])
        send_button.state(['disabled'])
        status.set('切断中…')

    def close():
        nonlocal closing
        if 'disabled' not in start_button.state():
            root.destroy()
            return
        closing = True
        stop()

    def paint(_event=None):
        nonlocal image_rect
        if current_frame is None:
            return
        image = current_frame.copy()
        image.thumbnail((max(1, canvas.winfo_width()), max(1, canvas.winfo_height())), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(image)
        canvas.configure(image=photo, text='')
        canvas.image = photo
        image_rect = (image.width, image.height)

    def poll():
        nonlocal shown, received_bytes, tick, has_connected, can_click, image_rect, current_frame, after_id
        try:
            item = latest.get_nowait()
        except queue.Empty:
            item = None
        if item is not None:
            image, count = item
            if not stopped.is_set():
                current_frame = image
                paint()
                shown += 1
                received_bytes += count
                has_connected = True
                send_button.state(['!disabled'])
        now = time.monotonic()
        if has_connected and not stopped.is_set() and now - tick >= 1:
            elapsed = now - tick
            scope = '操作許可' if can_click else '閲覧のみ'
            fps, mbps = shown / elapsed, received_bytes * 8 / elapsed / 1e6
            status.set(f'{scope} · 表示 {fps:.1f} FPS · 表示分 {mbps:.2f} Mbps')
            if metrics_log is not None:
                try:
                    metrics_log.add(round(fps, 2), round(mbps, 3))
                except OSError as exc:
                    stop()
                    messagebox.showerror('計測ファイル', str(exc), parent=root)
            tick, shown, received_bytes = now, 0, 0
        while not messages.empty():
            message = messages.get_nowait()
            if isinstance(message, tuple):
                choose_destination(root, stopped, message)
            elif isinstance(message, bool):
                can_click = message
                pressed_keys.clear()
                canvas.configure(cursor='crosshair' if can_click else '')
            elif message is None:
                if closing:
                    root.destroy()
                    return
                if stopped.is_set():
                    status.set('切断しました')
                stopped.set()
                shown = 0
                canvas.configure(image='', text='招待コードを入力して接続')
                canvas.configure(cursor='')
                canvas.image = None
                current_frame = None
                image_rect = None
                can_click = False
                start_button.state(['!disabled'])
                stop_button.state(['disabled'])
                send_button.state(['disabled'])
                audio_option.state(['!disabled'])
            else:
                if message.endswith('再接続中…'):
                    has_connected = False
                    shown = 0
                    send_button.state(['disabled'])
                status.set(message)
        after_id = root.after(20, poll)

    def pointer(event, action):
        nonlocal last_point
        if not can_click or stopped.is_set() or image_rect is None:
            return False
        width, height = image_rect
        left = (canvas.winfo_width() - width) // 2
        top = (canvas.winfo_height() - height) // 2
        point = map_point(event.x, event.y, left, top, width, height)
        if point is None and action in (LEFT_UP, RIGHT_UP):
            point = last_point
        if point is not None:
            if action in (LEFT_DOWN, RIGHT_DOWN):
                canvas.focus_set()
            last_point = point
            controls.add(action, *point)
            return True
        return False

    def key(event, action):
        if not can_click or stopped.is_set():
            return None
        if action == KEY_DOWN:
            code = pressed_keys.get(event.keycode) or virtual_key(event.keysym)
            if code is not None:
                pressed_keys[event.keycode] = code
        else:
            code = pressed_keys.pop(event.keycode, None)
        if code is not None:
            controls.add(action, code)
            return 'break'
        return None

    def release_controls(_event):
        pressed_keys.clear()
        if can_click and not stopped.is_set():
            controls.add(RELEASE)

    def wheel(event):
        if event.delta and pointer(event, MOVE):
            controls.add(WHEEL, min(8, max(1, abs(event.delta) // 120)), int(event.delta > 0))

    def fullscreen(_event=None):
        root.attributes('-fullscreen', not bool(root.attributes('-fullscreen')))
        return 'break'

    def open_rustdesk():
        device_id = simpledialog.askstring('RustDeskで開く', '接続先のRustDesk ID', parent=root)
        if device_id:
            try:
                launch_rustdesk(device_id)
            except (OSError, ValueError) as exc:
                messagebox.showerror('RustDeskで開く', str(exc), parent=root)

    def open_native():
        target = simpledialog.askstring('互換エンジンで接続', '検証用のプライベートIPv4アドレス', parent=root)
        if target:
            try:
                launch_native_engine(native_manifest, target)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                messagebox.showerror('互換エンジン', str(exc), parent=root)

    start_button = ttk.Button(bar, text='接続', style='Primary.TButton', command=start)
    start_button.grid(row=0, column=4, padx=8)
    stop_button = ttk.Button(bar, text='切断', command=stop, state='disabled')
    stop_button.grid(row=0, column=5)
    send_button = ttk.Button(bar, text='ファイルを送る', state='disabled',
                             command=lambda: pick_upload(root, stopped, offers))
    send_button.grid(row=0, column=6, padx=(8, 0))
    audio_option = ttk.Checkbutton(bar, text='音声を再生', variable=listen_audio)
    audio_option.grid(row=0, column=7)
    code_entry.bind('<Return>', lambda _event: start_button.invoke())
    menu = tk.Menu(root)
    view_menu = tk.Menu(menu, tearoff=False)
    view_menu.add_command(label='全画面表示を切り替え', accelerator='F11', command=fullscreen)
    view_menu.add_command(label='RustDeskで開く…', command=open_rustdesk)
    if native_manifest is not None:
        view_menu.add_command(label='RustDesk互換エンジンで接続…', command=open_native)
    menu.add_cascade(label='表示', menu=view_menu)
    root.configure(menu=menu)
    for pattern, action in (('<Motion>', MOVE), ('<ButtonPress-1>', LEFT_DOWN),
                            ('<ButtonRelease-1>', LEFT_UP), ('<ButtonPress-3>', RIGHT_DOWN),
                            ('<ButtonRelease-3>', RIGHT_UP)):
        canvas.bind(pattern, lambda event, kind=action: pointer(event, kind))
    canvas.bind('<KeyPress>', lambda event: key(event, KEY_DOWN))
    canvas.bind('<KeyRelease>', lambda event: key(event, KEY_UP))
    canvas.bind('<F11>', fullscreen)
    root.bind('<F11>', fullscreen)
    canvas.bind('<MouseWheel>', wheel)
    canvas.bind('<FocusOut>', release_controls)
    canvas.bind('<Configure>', paint)
    root.protocol('WM_DELETE_WINDOW', close)
    root.bind('<Destroy>', lambda event: root.after_cancel(after_id) if event.widget is root and after_id else None)
    after_id = root.after(20, poll)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=('host', 'view'))
    parser.add_argument('--address', default='127.0.0.1', type=lan_address)
    parser.add_argument('--port', type=int, default=PORT, choices=range(1024, 65536), metavar='1024-65535')
    parser.add_argument('--relay', metavar='HOST:PORT')
    parser.add_argument('--relay-key', type=Path, metavar='FILE')
    parser.add_argument('--route', metavar='HEX')
    parser.add_argument('--metrics-log', type=Path, metavar='CSV')
    parser.add_argument('--native-engine', type=Path, metavar='MANIFEST')
    settings = parser.parse_args()
    relay = None
    if settings.relay or settings.relay_key or settings.route:
        if not (settings.relay and settings.relay_key and settings.route):
            parser.error('--relay, --relay-key and --route must be given together')
        try:
            host, port = settings.relay.rsplit(':', 1)
            if not host or not 1 <= int(port) <= 65535:
                raise ValueError('invalid relay address')
            relay = RelayEndpoint((host, int(port)), token(settings.route, 16), load_key(settings.relay_key))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    ctypes.WinDLL('user32').SetProcessDPIAware()
    run = run_host if settings.role == 'host' else run_view
    columns = ('p50_ms', 'p95_ms', 'samples') if settings.role == 'host' else ('display_fps', 'display_mbps')
    with ExitStack() as cleanup:
        try:
            log = cleanup.enter_context(MetricsLog(settings.metrics_log, columns)) if settings.metrics_log else None
        except OSError as exc:
            parser.error(str(exc))
        run(settings.address, settings.port, relay, log, settings.native_engine)


if __name__ == '__main__':
    main()
