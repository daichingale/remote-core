"""Small, dependency-free desktop design system for Remote Core."""

from tkinter import ttk

SURFACE, PANEL = '#F2F5FA', '#FFFFFF'
INK, MUTED = '#142239', '#485A71'
BLUE, BLUE_ACTIVE = '#154BB7', '#104094'
LINE, FOCUS = '#CBD5E3', '#2E64C6'
VIEWPORT = '#101B2D'


def configure(root):
    root.configure(background=SURFACE)
    style = ttk.Style(root)
    if 'clam' in style.theme_names():
        style.theme_use('clam')
    style.configure('.', font='TkDefaultFont', background=SURFACE, foreground=INK)
    style.configure('TLabel', background=SURFACE, foreground=INK)
    style.configure('TFrame', background=SURFACE)
    style.configure('Card.TFrame', background=PANEL, borderwidth=1, relief='solid',
                    bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
    style.configure('Card.TLabel', background=PANEL, foreground=INK)
    style.configure('CardTitle.TLabel', background=PANEL, foreground=INK, font=('TkDefaultFont', 13, 'bold'))
    style.configure('CardMuted.TLabel', background=PANEL, foreground=MUTED)
    style.configure('Brand.TLabel', font=('TkDefaultFont', 22, 'bold'), foreground=INK)
    style.configure('Muted.TLabel', foreground=MUTED)
    style.configure('Status.TLabel', background=PANEL, foreground=INK, padding=(12, 7))
    style.configure('TButton', background=PANEL, foreground=INK, padding=(11, 7),
                    bordercolor=LINE, lightcolor=PANEL, darkcolor=PANEL, focusthickness=2, focuscolor=FOCUS)
    style.map('TButton', foreground=[('disabled', MUTED)], background=[('disabled', SURFACE),
              ('pressed', '#DEE8F6'), ('active', '#EAF1FB')], bordercolor=[('focus', FOCUS)])
    style.configure('Primary.TButton', background=BLUE, foreground='#FFFFFF', bordercolor=BLUE,
                    lightcolor=BLUE, darkcolor=BLUE, padding=(12, 8), focuscolor='#FFFFFF')
    style.map('Primary.TButton', background=[('disabled', '#DEE8F6'), ('pressed', BLUE_ACTIVE), ('active', BLUE_ACTIVE)],
              foreground=[('disabled', MUTED)], bordercolor=[('focus', FOCUS)])
    for variant in ('TEntry', 'TCombobox'):
        style.configure(variant, fieldbackground=PANEL, foreground=INK, bordercolor=LINE, padding=(4, 5))
        style.map(variant, bordercolor=[('focus', FOCUS)], fieldbackground=[('readonly', PANEL)])
    return style
