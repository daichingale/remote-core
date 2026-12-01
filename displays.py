"""Windows display selection with explicit capture bounds."""

from dataclasses import dataclass
import ctypes
from ctypes import wintypes

from PIL import ImageGrab


@dataclass(frozen=True)
class Display:
    device: str
    bounds: tuple[int, int, int, int]
    primary: bool

    @property
    def label(self):
        left, top, right, bottom = self.bounds
        primary = ' · メイン' if self.primary else ''
        name = self.device.rsplit('\\', 1)[-1]
        return f'{name} · {right - left}×{bottom - top}{primary}'


class _MonitorInfo(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT), ('work', wintypes.RECT),
                ('flags', wintypes.DWORD), ('device', wintypes.WCHAR * 32)]


def list_displays():
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes = (wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                            callback_type, wintypes.LPARAM)
    user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_MonitorInfo))
    found = []

    @callback_type
    def read(monitor, _hdc, _rect, _data):
        info = _MonitorInfo()
        info.size = ctypes.sizeof(info)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return False
        area = info.monitor
        found.append(Display(info.device, (area.left, area.top, area.right, area.bottom), bool(info.flags & 1)))
        return True

    if not user32.EnumDisplayMonitors(None, None, read, 0) or not found:
        raise OSError('共有できるディスプレイを確認できませんでした。')
    return sorted(found, key=lambda display: (not display.primary, display.device))


def virtual_bounds(displays):
    return (min(d.bounds[0] for d in displays), min(d.bounds[1] for d in displays),
            max(d.bounds[2] for d in displays), max(d.bounds[3] for d in displays))


def capture_display(display, bounds, enumerate_displays=list_displays, grab=ImageGrab.grab):
    current = enumerate_displays()
    if display not in current or virtual_bounds(current) != bounds:
        raise ValueError('ディスプレイの構成が変更されたため、共有を停止しました。')
    return grab(bbox=display.bounds, all_screens=True)


def map_virtual_point(x, y, display, desktop):
    left, top, right, bottom = display
    x0, y0, x1, y1 = desktop
    pixel_x = left + x * (right - left - 1) // 65535
    pixel_y = top + y * (bottom - top - 1) // 65535
    return ((pixel_x - x0) * 65535 // max(1, x1 - x0 - 1),
            (pixel_y - y0) * 65535 // max(1, y1 - y0 - 1))
