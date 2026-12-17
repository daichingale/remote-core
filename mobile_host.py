"""Windows consent and session lifetime for the browser viewer."""

from dataclasses import replace
from queue import Empty, Queue
import tkinter as tk
from threading import Thread
from tkinter import messagebox, ttk

from PIL import ImageTk
import qrcode
from qrcode.image.pil import PilImage

from displays import capture_display, list_displays, virtual_bounds
from mobile_standby import MobileStandby, forget_standby, load_standby, save_standby, startup_diagnostic
from mobile_view import BrowserServer, BrowserSession, SAVER_QUALITY, private_url
from remote_input import WindowsInput
from tailscale_status import check_serve
from ui_theme import configure


def run_mobile_host(*, startup=False):
    error = ''
    try:
        saved = load_standby()
    except OSError as exc:
        saved, error = None, str(exc)
    if startup and saved is None and not error:
        return

    root = tk.Tk()
    configure(root)
    root.title('Remote Core · スマホに画面を共有')
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=20)
    panel.grid(sticky='nsew')
    ttk.Label(panel, text='スマホに画面を共有', style='Brand.TLabel').grid(row=0, column=0, columnspan=2, sticky='w')
    ttk.Label(panel, text='Tailscale ServeのHTTPSアドレス', style='Muted.TLabel').grid(row=1, column=0, sticky='nw')
    url = ttk.Entry(panel, width=54)
    url.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(4, 10))
    displays = list_displays()
    ttk.Label(panel, text='最初に共有する画面').grid(row=3, column=0, sticky='w')
    monitor = ttk.Combobox(panel, values=[display.label for display in displays], state='readonly')
    monitor.current(0)
    monitor.grid(row=4, column=0, sticky='ew', pady=(4, 10))
    ttk.Label(panel, text='転送画質').grid(row=3, column=1, sticky='w', padx=(8, 0))
    quality = ttk.Combobox(panel, values=('節約（最大640px）', '文字優先（最大1280px）'), state='readonly', width=19)
    quality.current(0)
    quality.grid(row=4, column=1, sticky='ew', padx=(8, 0), pady=(4, 10))
    control = tk.BooleanVar(root, value=False)
    switching = tk.BooleanVar(root, value=False)
    control_option = ttk.Checkbutton(panel, text='スマホからの操作を許可', variable=control)
    control_option.grid(row=5, column=0, columnspan=2, sticky='w')
    switching_option = ttk.Checkbutton(panel, text='スマホからすべてのディスプレイに切り替えることを許可', variable=switching)
    switching_option.grid(row=6, column=0, columnspan=2, sticky='w', pady=(0, 8))
    standby = tk.BooleanVar(root, value=False)
    standby_option = ttk.Checkbutton(panel, text='Windowsサインイン後、登録した端末からの接続を自動で待つ',
                                     variable=standby)
    standby_option.grid(row=7, column=0, columnspan=2, sticky='w', pady=(0, 8))
    if len(displays) == 1:
        switching_option.state(['disabled'])
    qr = ttk.Label(panel)
    qr.grid(row=8, column=0, columnspan=2)
    qr.grid_remove()
    code = tk.StringVar(root)
    ttk.Label(panel, text='手入力する場合の招待コード').grid(row=9, column=0, sticky='w')
    ttk.Entry(panel, textvariable=code, state='readonly').grid(row=10, column=0, columnspan=2, sticky='ew')
    status = tk.StringVar(root, value='共有していません')
    ttk.Label(panel, textvariable=status, wraplength=420).grid(row=11, column=0, columnspan=2, sticky='w', pady=10)
    server = None
    running = None

    def hide_invitation():
        code.set('')
        qr.configure(image='')
        qr.image = None
        qr.grid_remove()

    def start():
        if saved is not None:
            return start_server(saved, enrolling=False)
        try:
            origin = private_url(url.get())
        except ValueError as exc:
            status.set(str(exc))
            return
        selected = displays[monitor.current()]
        shared = displays if switching.get() else [selected]
        mode = 'マウスと文字入力を許可します。' if control.get() else '閲覧のみで共有します。'
        scope = '\n'.join(display.label for display in shared)
        notice = ('\n登録後180日間、このブラウザーから接続できます。Windowsへのサインイン後は自動で待機し、×を押しても待機は続きます。'
                  if standby.get() else '')
        if not messagebox.askyesno('スマホへの共有', f'共有するディスプレイ\n{scope}\n\n{mode}{notice}\n開始しますか？',
                                   parent=root):
            return
        settings = MobileStandby(origin, selected.device, control.get(), switching.get(), quality.current() == 1)
        start_server(settings, enrolling=standby.get())

    def start_server(settings, *, enrolling):
        nonlocal server, running
        if settings.registration and settings.registration.expired():
            status.set('登録から180日が経過しました。登録を解除して、もう一度登録してください。')
            return
        try:
            unchanged = list_displays() == displays
        except OSError as exc:
            status.set(str(exc))
            return
        if not unchanged:
            status.set('ディスプレイの構成が変わりました。この画面を開き直してください。')
            return
        selected = next((display for display in displays if display.device == settings.display), None)
        if selected is None:
            status.set('登録時のディスプレイが見つかりません。元のディスプレイを接続するか、再登録してください。')
            return
        shared = displays if settings.switching else [selected]
        desktop = virtual_bounds(displays)

        def check_layout():
            if list_displays() != displays:
                raise RuntimeError('ディスプレイの構成が変更されました。')

        def capture(index):
            check_layout()
            return capture_display(shared[index], desktop, enumerate_displays=lambda: displays)

        def input_for(index):
            return WindowsInput(shared[index].bounds, desktop)

        def register(registration):
            save_standby(settings, registration)

        session = BrowserSession(settings.origin, capture, [display.label for display in shared],
                                 initial=shared.index(selected), input_factory=input_for if settings.control else None,
                                 validate_layout=check_layout, quality=(1280, 72) if settings.high_quality else SAVER_QUALITY,
                                 registration=settings.registration, register_device=register if enrolling else None)
        qr_image = None
        if settings.registration is None:
            qr_bitmap = qrcode.make(session.invitation_url(), image_factory=PilImage, box_size=6, border=4)
            qr_image = ImageTk.PhotoImage(qr_bitmap.get_image(), master=root)
        try:
            server = BrowserServer(session)
        except OSError:
            status.set('スマホ向けの共有を開始できませんでした。ほかの共有ウィンドウを閉じてください。')
            return
        running = settings
        Thread(target=server.serve_forever, kwargs={'poll_interval': .1}, daemon=True).start()
        if qr_image is not None:
            qr.configure(image=qr_image)
            qr.image = qr_image
            qr.grid()
            code.set(session.ticket)
            status.set('スマホでQRコードを読み取り、開いたページをブックマークしてください。招待は2分間有効です。'
                       if enrolling else 'スマホでQRコードを読み取ってください。招待は2分間有効です。')
        else:
            show_standby(settings)
        sync_controls()
        root.after(250, update_status, session)
        return True

    def show_standby(settings):
        mode = '操作許可' if settings.control else '閲覧のみ'
        root.title('Remote Core · 自動待機中')
        status.set(f'登録したブラウザーから接続できます（{mode}）。\n{settings.origin}'
                   '\n×で最小化できます。待機をやめるときは「停止（一時）」を押してください。')

    def update_status(session):
        nonlocal saved
        if server is None or server.session is not session:
            return
        state = session.status()
        if state == 'active' and code.get():
            hide_invitation()
            if session.registration is not None:
                saved = replace(running, registration=session.registration)
                sync_controls()
                show_standby(saved)
            else:
                mode = '操作許可' if session.input_factory is not None else '閲覧のみ'
                status.set(f'スマホに画面を共有中 · {mode}')
        elif state in ('closed', 'expired'):
            stop()
            if state == 'expired':
                status.set('登録期限が切れました。登録を解除してやり直してください。'
                           if saved is not None else '招待コードの期限が切れました。')
            else:
                status.set('共有を停止しました。ディスプレイの構成を確認してください。')
            return
        root.after(250, update_status, session)

    def stop():
        nonlocal server, saved
        if server is not None:
            server.session.stop()
            if server.session.registration is not None:
                saved = replace(running, registration=server.session.registration)
            server.shutdown()
            server.server_close()
            server = None
        hide_invitation()
        root.title('Remote Core · スマホに画面を共有')
        if saved is None:
            control.set(False)
            switching.set(False)
            standby.set(False)
        sync_controls()
        status.set('停止中です。次回のWindowsサインイン時に自動起動します。' if saved else '共有していません')

    def revoke():
        nonlocal saved, error
        if not messagebox.askyesno('登録を解除', '登録したブラウザーとWindowsの自動起動を解除しますか？', parent=root):
            return
        stop()
        try:
            forget_standby()
        except OSError as exc:
            status.set(f'解除処理を完了できませんでした。もう一度解除してください。\n{exc}')
            return
        saved = None
        error = ''
        stop()
        status.set('ブラウザーの登録と自動起動を解除しました。')

    def sync_controls():
        locked = server is not None or saved is not None or error
        url.state(['readonly' if locked else '!readonly'])
        for option in (monitor, quality, control_option, switching_option, standby_option):
            disabled = locked or (option is switching_option and len(displays) == 1)
            option.state(['disabled' if disabled else '!disabled'])
        share.configure(text='接続待機を開始' if saved else '共有を開始')
        share.state(['disabled' if server is not None or error else '!disabled'])
        stop_button.state(['disabled' if server is None else '!disabled'])
        revoke_button.state(['!disabled' if saved or error else 'disabled'])

    def close():
        if server is not None and server.session.registration is not None and server.session.status() == 'active':
            root.iconify()
            return
        stop()
        root.destroy()

    def diagnose():
        diagnosis_button.state(['disabled'])
        result = Queue()

        def poll():
            try:
                addresses, detail = result.get_nowait()
            except Empty:
                root.after(100, poll)
                return
            diagnosis_button.state(['!disabled'])
            entered = url.get().strip().rstrip('/')
            if addresses and not entered and not url.instate(['readonly']):
                url.insert(0, addresses[0])
            if addresses and entered and entered not in addresses:
                detail += '\n入力欄と一致する転送がありません。'
            if addresses:
                detail += '\n' + '\n'.join(addresses)
            detail += '\n共有状態: ' + ('待ち受け中' if server is not None else '停止中')
            detail += '\n次回サインイン時の自動起動: ' + startup_diagnostic(saved, config_invalid=bool(error))
            detail += '\nWindowsサインイン前の接続: 未対応'
            messagebox.showinfo('スマホ接続の診断', detail, parent=root)

        Thread(target=lambda: result.put(check_serve()), daemon=True).start()
        root.after(100, poll)

    share = ttk.Button(panel, text='共有を開始', style='Primary.TButton', command=start)
    share.grid(row=12, column=0, sticky='w')
    stop_button = ttk.Button(panel, text='停止（一時）', command=stop)
    stop_button.grid(row=12, column=1, sticky='e')
    revoke_button = ttk.Button(panel, text='登録と自動起動を解除', command=revoke)
    revoke_button.grid(row=13, column=0, sticky='w', pady=(8, 0))
    diagnosis_button = ttk.Button(panel, text='接続を診断', command=diagnose)
    diagnosis_button.grid(row=13, column=1, sticky='e', pady=(8, 0))
    root.protocol('WM_DELETE_WINDOW', close)
    if saved is not None:
        url.insert(0, saved.origin)
        monitor.current(next((i for i, display in enumerate(displays) if display.device == saved.display), 0))
        quality.current(int(saved.high_quality))
        control.set(saved.control)
        switching.set(saved.switching)
        standby.set(True)
        status.set('このPCにスマホの登録が保存されています。')
    elif error:
        status.set(error)
    sync_controls()
    def start_on_sign_in():
        if start():
            root.iconify()

    if startup and saved is not None:
        root.after_idle(start_on_sign_in)
    root.mainloop()
