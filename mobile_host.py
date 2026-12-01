"""Windows consent and session lifetime for the browser viewer."""

import tkinter as tk
from threading import Thread
from tkinter import messagebox, ttk

from PIL import ImageTk
import qrcode
from qrcode.image.pil import PilImage

from displays import capture_display, list_displays, virtual_bounds
from mobile_view import BrowserServer, BrowserSession, private_url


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
    ttk.Label(panel, text='共有する画面').grid(row=2, column=0, sticky='w')
    monitor = ttk.Combobox(panel, values=[display.label for display in displays], state='readonly')
    monitor.current(0)
    monitor.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(4, 10))
    qr = ttk.Label(panel)
    qr.grid(row=4, column=0, columnspan=2)
    qr.grid_remove()
    code = tk.StringVar(root)
    ttk.Label(panel, text='手入力する場合の招待コード').grid(row=5, column=0, sticky='w')
    ttk.Entry(panel, textvariable=code, state='readonly').grid(row=6, column=0, columnspan=2, sticky='ew')
    status = tk.StringVar(root, value='共有していません')
    ttk.Label(panel, textvariable=status, wraplength=420).grid(row=7, column=0, columnspan=2, sticky='w', pady=10)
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
        selected = displays[monitor.current()]
        if not messagebox.askyesno('スマホへの共有', f'{selected.label} を閲覧のみで共有します。開始しますか？', parent=root):
            return
        desktop = virtual_bounds(displays)
        session = BrowserSession(origin, lambda: capture_display(selected, desktop))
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
            status.set('スマホに画面を共有中 · 閲覧のみ')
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
        share.state(['!disabled'])
        stop_button.state(['disabled'])
        status.set('共有していません')

    def close():
        stop()
        root.destroy()

    share = ttk.Button(panel, text='共有を開始', command=start)
    share.grid(row=8, column=0, sticky='w')
    stop_button = ttk.Button(panel, text='共有を停止', command=stop, state='disabled')
    stop_button.grid(row=8, column=1, sticky='e')
    root.protocol('WM_DELETE_WINDOW', close)
    root.mainloop()
