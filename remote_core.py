"""Windows entry point for Remote Core."""

import ctypes
import ipaddress
import socket
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from desk_preview import PORT, main as command_line, run_host, run_view
from invitation import lan_address
from mobile_host import run_mobile_host
from ui_theme import configure


LOOPBACK = '127.0.0.1'


def local_addresses():
    try:
        records = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        records = []
    addresses = []
    for record in records:
        try:
            address = lan_address(record[4][0])
        except ValueError:
            continue
        if not ipaddress.IPv4Address(address).is_loopback and address not in addresses:
            addresses.append(address)
    return addresses


def choose_role(addresses):
    root = tk.Tk()
    configure(root)
    root.title('Remote Core')
    root.minsize(660, 420)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    panel = ttk.Frame(root, padding=(24, 20))
    panel.grid(sticky='nsew')
    panel.columnconfigure((0, 1), weight=1, uniform='actions')
    ttk.Label(panel, text='Remote Core', style='Brand.TLabel').grid(columnspan=2, sticky='w')
    ttk.Label(panel, text='離れた場所から、いつものPCを。', style='Muted.TLabel').grid(
        row=1, columnspan=2, sticky='w', pady=(2, 14))

    def card(column, title, body):
        frame = ttk.Frame(panel, style='Card.TFrame', padding=14)
        frame.grid(row=2, column=column, sticky='nsew', padx=(0, 6) if column == 0 else (6, 0))
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text=title, style='CardTitle.TLabel').grid(column=0, sticky='w')
        ttk.Label(frame, text=body, wraplength=242, justify='left', style='CardMuted.TLabel').grid(
            column=0, sticky='w', pady=(4, 10))
        return frame

    view = card(0, '別のPCに接続', '相手のPCで発行した招待コードを貼り付けて接続します。')
    host = card(1, 'このPCの画面を共有', '同じプライベートLAN内のPCへ、1回限りの招待コードを発行します。')
    this_pc = 'このPCだけで試す'
    ttk.Label(host, text='このPCのLANアドレス', style='CardMuted.TLabel').grid(sticky='w')
    address = ttk.Combobox(host, values=[*addresses, this_pc], state='readonly', width=22)
    address.grid(sticky='ew', pady=(3, 8))
    address.current(0)
    if not addresses:
        ttk.Label(host, text='LANアドレスなし。別のPCへ共有する場合は、ネットワークにつないで開き直してください。',
                  wraplength=242, justify='left', style='CardMuted.TLabel').grid(sticky='w', pady=(0, 6))

    selection = None

    def select(role):
        nonlocal selection
        selected = address.get()
        selection = role, selected if role == 'host' and selected != this_pc else LOOPBACK
        root.destroy()

    join = ttk.Button(view, text='招待コードで接続する', style='Primary.TButton', command=lambda: select('view'))
    join.grid(sticky='ew', pady=(2, 0))
    ttk.Button(host, text='画面を共有する', command=lambda: select('host')).grid(sticky='ew')
    phone = ttk.Frame(panel, style='Card.TFrame', padding=14)
    phone.grid(row=3, columnspan=2, sticky='ew', pady=(12, 0))
    phone.columnconfigure(0, weight=1)
    ttk.Label(phone, text='スマホから接続', style='CardTitle.TLabel').grid(row=0, column=0, sticky='w')
    ttk.Label(phone, text='Tailscaleで接続し、QRコードを発行します。', style='CardMuted.TLabel',
              wraplength=300).grid(row=1, column=0, sticky='w')
    ttk.Button(phone, text='スマホに画面を共有する', command=lambda: select('mobile')).grid(
        row=0, column=1, rowspan=2, sticky='e', padx=(8, 0))

    ttk.Label(panel, text='既定は閲覧のみ  ・  共有側の許可がない限り操作できません', style='Muted.TLabel',
              wraplength=550).grid(row=4, columnspan=2, sticky='w', pady=(10, 0))
    join.focus_set()
    root.mainloop()
    return selection


def main():
    startup = sys.argv[1:] == ['--mobile-standby']
    if len(sys.argv) > 1 and not startup:
        command_line()
        return
    ctypes.WinDLL('user32').SetProcessDPIAware()
    try:
        if startup:
            run_mobile_host(startup=True)
        else:
            selection = choose_role(local_addresses())
            if selection is None:
                return
            role, address = selection
            if role == 'mobile':
                run_mobile_host()
            else:
                (run_host if role == 'host' else run_view)(address, PORT)
    except (OSError, tk.TclError) as exc:
        messagebox.showerror('Remote Core', f'画面を開けませんでした。\n{exc}')


if __name__ == '__main__':
    main()
