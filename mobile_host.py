"""Windows consent and session lifetime for the browser viewer."""

import tkinter as tk
from threading import Thread
from tkinter import messagebox, ttk

from PIL import ImageTk
import qrcode
from qrcode.image.pil import PilImage

from displays import capture_display, list_displays, virtual_bounds
from mobile_view import BrowserServer, BrowserSession, private_url
from remote_input import WindowsInput


def run_mobile_host():
    root = tk.Tk()
    root.title('Remote Core · スマホに画面を共有')
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=20)
    panel.grid(sticky='nsew')
    ttk.Label(panel, text='Tailscale ServeのHTTPSアドレス').grid(row=0, column=0, sticky='w')
    url = ttk.Entry(panel, width=54)
    url.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(4, 10))
    displays = list_displays()
    ttk.Label(panel, text='最初に共有する画面').grid(row=2, column=0, sticky='w')
    monitor = ttk.Combobox(panel, values=[display.label for display in displays], state='readonly')
    monitor.current(0)
    monitor.grid(row=3, column=0, sticky='ew', pady=(4, 10))
    ttk.Label(panel, text='転送画質').grid(row=2, column=1, sticky='w', padx=(8, 0))
    quality = ttk.Combobox(panel, values=('軽量（960px）', '文字優先（1280px）'), state='readonly', width=19)
    quality.current(0)
    quality.grid(row=3, column=1, sticky='ew', padx=(8, 0), pady=(4, 10))
    control = tk.BooleanVar(root, value=False)
    switching = tk.BooleanVar(root, value=False)
    control_option = ttk.Checkbutton(panel, text='スマホからの操作を許可', variable=control)
    control_option.grid(row=4, column=0, columnspan=2, sticky='w')
    switching_option = ttk.Checkbutton(panel, text='スマホからすべてのディスプレイに切り替えることを許可', variable=switching)
    switching_option.grid(row=5, column=0, columnspan=2, sticky='w', pady=(0, 8))
    if len(displays) == 1:
        switching_option.state(['disabled'])
    qr = ttk.Label(panel)
    qr.grid(row=6, column=0, columnspan=2)
    qr.grid_remove()
    code = tk.StringVar(root)
    ttk.Label(panel, text='手入力する場合の招待コード').grid(row=7, column=0, sticky='w')
    ttk.Entry(panel, textvariable=code, state='readonly').grid(row=8, column=0, columnspan=2, sticky='ew')
    status = tk.StringVar(root, value='共有していません')
    ttk.Label(panel, textvariable=status, wraplength=420).grid(row=9, column=0, columnspan=2, sticky='w', pady=10)
    server = None

    def hide_invitation():
        code.set('')
        qr.configure(image='')
        qr.image = None
        qr.grid_remove()

    def start():
        nonlocal server
        try:
            origin = private_url(url.get())
        except ValueError as exc:
            status.set(str(exc))
            return
        try:
            unchanged = list_displays() == displays
        except OSError as exc:
            status.set(str(exc))
            return
        if not unchanged:
            status.set('ディスプレイの構成が変わりました。この画面を開き直してください。')
            return
        selected = displays[monitor.current()]
        shared = displays if switching.get() else [selected]
        mode = 'マウスと文字入力を許可します。' if control.get() else '閲覧のみで共有します。'
        scope = '\n'.join(display.label for display in shared)
        if not messagebox.askyesno('スマホへの共有', f'共有するディスプレイ\n{scope}\n\n{mode}\n開始しますか？', parent=root):
            return
        desktop = virtual_bounds(displays)

        def check_layout():
            if list_displays() != displays:
                raise OSError('ディスプレイの構成が変更されました。')

        def capture(index):
            check_layout()
            return capture_display(shared[index], desktop, enumerate_displays=lambda: displays)

        def input_for(index):
            return WindowsInput(shared[index].bounds, desktop)

        session = BrowserSession(origin, capture, [display.label for display in shared], initial=shared.index(selected),
                                 input_factory=input_for if control.get() else None, validate_layout=check_layout,
                                 quality=(1280, 72) if quality.current() == 1 else (960, 60))
        qr_bitmap = qrcode.make(session.invitation_url(), image_factory=PilImage, box_size=6, border=4)
        qr_image = ImageTk.PhotoImage(qr_bitmap.get_image(), master=root)
        try:
            server = BrowserServer(session)
        except OSError:
            status.set('スマホ向けの共有を開始できませんでした。ほかの共有ウィンドウを閉じてください。')
            return
        Thread(target=server.serve_forever, kwargs={'poll_interval': .1}, daemon=True).start()
        qr.configure(image=qr_image)
        qr.image = qr_image
        qr.grid()
        code.set(session.ticket)
        url.state(['readonly'])
        monitor.state(['disabled'])
        quality.state(['disabled'])
        control_option.state(['disabled'])
        switching_option.state(['disabled'])
        share.state(['disabled'])
        stop_button.state(['!disabled'])
        status.set('スマホのカメラでQRコードを読み取り、表示されたリンクを開いてください。有効期限は2分です。')
        root.after(250, update_status, session)

    def update_status(session):
        if server is None or server.session is not session:
            return
        state = session.status()
        if state == 'active' and code.get():
            hide_invitation()
            mode = '操作許可' if session.input_factory is not None else '閲覧のみ'
            status.set(f'スマホに画面を共有中 · {mode}')
        elif state in ('closed', 'expired'):
            stop()
            status.set('共有を停止しました。' if state == 'closed' else '招待コードの期限が切れました。')
            return
        root.after(250, update_status, session)

    def stop():
        nonlocal server
        if server is not None:
            server.session.stop()
            server.shutdown()
            server.server_close()
            server = None
        hide_invitation()
        url.state(['!readonly'])
        monitor.state(['!disabled'])
        quality.state(['!disabled'])
        control.set(False)
        switching.set(False)
        control_option.state(['!disabled'])
        if len(displays) > 1:
            switching_option.state(['!disabled'])
        share.state(['!disabled'])
        stop_button.state(['disabled'])
        status.set('共有していません')

    def close():
        stop()
        root.destroy()

    share = ttk.Button(panel, text='共有を開始', command=start)
    share.grid(row=10, column=0, sticky='w')
    stop_button = ttk.Button(panel, text='共有を停止', command=stop, state='disabled')
    stop_button.grid(row=10, column=1, sticky='e')
    root.protocol('WM_DELETE_WINDOW', close)
    root.mainloop()
