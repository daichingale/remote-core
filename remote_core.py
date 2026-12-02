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
    root.title('Remote Core')
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=22)
    panel.grid(sticky='nsew')
    ttk.Label(panel, text='LANアドレス（共有するPC）').grid(sticky='w')
    this_pc = 'このPCだけで試す'
    address = ttk.Combobox(panel, values=[*addresses, this_pc], state='readonly', width=30)
    address.grid(sticky='ew', pady=(5, 12))
    address.current(0)
    if not addresses:
        ttk.Label(panel, text='LANアドレスがありません。同じWi-Fiや有線LANに接続してから開き直してください。',
                  wraplength=320).grid(sticky='w', pady=(0, 12))

    selection = None

    def select(role):
        nonlocal selection
        selected = address.get()
        selection = role, LOOPBACK if role == 'view' or selected == this_pc else selected
        root.destroy()

    ttk.Button(panel, text='画面を共有する', command=lambda: select('host')).grid(sticky='ew', pady=(0, 6))
    ttk.Button(panel, text='招待コードで接続する', command=lambda: select('view')).grid(sticky='ew')
    ttk.Button(panel, text='スマホに画面を共有する', command=lambda: select('mobile')).grid(sticky='ew', pady=(6, 0))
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
