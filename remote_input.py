"""Bounded input messages and Windows input for a consented session."""

from collections import deque
import ctypes
from ctypes import wintypes
import struct
from threading import Lock

from displays import map_virtual_point

MOVE, LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, KEY_DOWN, KEY_UP, RELEASE, WHEEL = range(1, 10)
EVENT = struct.Struct('!BHH')
MAX_EVENTS = 24

KEYS = {
    **{str(i): ord(str(i)) for i in range(10)},
    **{chr(i).lower(): i for i in range(ord('A'), ord('Z') + 1)},
    **{f'F{i}': 0x6F + i for i in range(1, 13)},
    'BackSpace': 0x08, 'Tab': 0x09, 'Return': 0x0D, 'Escape': 0x1B,
    'Shift_L': 0xA0, 'Shift_R': 0xA1, 'Control_L': 0xA2, 'Control_R': 0xA3,
    'Alt_L': 0xA4, 'Alt_R': 0xA5, 'space': 0x20,
    'Prior': 0x21, 'Next': 0x22, 'End': 0x23, 'Home': 0x24,
    'Left': 0x25, 'Up': 0x26, 'Right': 0x27, 'Down': 0x28,
    'Insert': 0x2D, 'Delete': 0x2E,
    'minus': 0xBD, 'underscore': 0xBD, 'equal': 0xBB, 'plus': 0xBB,
    'comma': 0xBC, 'less': 0xBC, 'period': 0xBE, 'greater': 0xBE,
    'slash': 0xBF, 'question': 0xBF, 'semicolon': 0xBA, 'colon': 0xBA,
    'apostrophe': 0xDE, 'quotedbl': 0xDE, 'bracketleft': 0xDB, 'braceleft': 0xDB,
    'bracketright': 0xDD, 'braceright': 0xDD, 'backslash': 0xDC, 'bar': 0xDC,
    'grave': 0xC0, 'asciitilde': 0xC0,
    **{symbol: ord(digit) for symbol, digit in zip(
        ('exclam', 'at', 'numbersign', 'dollar', 'percent', 'asciicircum', 'ampersand', 'asterisk', 'parenleft', 'parenright'),
        '1234567890')},
}
KEY_CODES = frozenset(KEYS.values())
EXTENDED = frozenset((*range(0x21, 0x29), 0x2D, 0x2E, 0xA3, 0xA5))
POINTER = frozenset((MOVE, LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP))


def virtual_key(keysym):
    return KEYS.get(keysym, KEYS.get(keysym.lower()))


def decode_batch(payload):
    if not payload or len(payload) % EVENT.size or len(payload) > MAX_EVENTS * EVENT.size:
        raise ValueError('入力データの長さが不正です。')
    events = list(EVENT.iter_unpack(payload))
    for action, x, y in events:
        if action in POINTER:
            continue
        if action in (KEY_DOWN, KEY_UP) and x in KEY_CODES and y == 0:
            continue
        if action == RELEASE and x == y == 0:
            continue
        if action == WHEEL and 1 <= x <= 8 and y in (0, 1):
            continue
        raise ValueError('未対応の遠隔入力です。')
    return events


class InputBuffer:
    def __init__(self):
        self._events = deque()
        self._lock = Lock()

    def add(self, action, x=0, y=0):
        with self._lock:
            if action == MOVE and self._events and self._events[-1][0] == MOVE:
                self._events[-1] = (action, x, y)
                return
            if action == RELEASE or len(self._events) >= 2 * MAX_EVENTS:
                self._events.clear()
                self._events.append((RELEASE, 0, 0))
                return
            self._events.append((action, x, y))

    def take(self):
        with self._lock:
            return [self._events.popleft() for _ in range(min(MAX_EVENTS, len(self._events)))]

    def clear(self):
        with self._lock:
            self._events.clear()


class InputSession:
    def __init__(self, backend):
        self.backend = backend
        self.keys = set()
        self.buttons = set()

    def handle(self, action, x, y):
        if action in POINTER:
            self.backend.move(x, y)
            if action == MOVE:
                return
            button = 'left' if action in (LEFT_DOWN, LEFT_UP) else 'right'
            down = action in (LEFT_DOWN, RIGHT_DOWN)
            if down and button not in self.buttons:
                self.backend.button(button, True)
                self.buttons.add(button)
            elif not down and button in self.buttons:
                self.backend.button(button, False)
                self.buttons.remove(button)
        elif action == KEY_DOWN:
            self.backend.key(x, True)
            self.keys.add(x)
        elif action == KEY_UP and x in self.keys:
            self.backend.key(x, False)
            self.keys.remove(x)
        elif action == RELEASE:
            self.release()
        elif action == WHEEL:
            self.backend.wheel(x if y else -x)

    def release(self):
        errors = []
        for release, active in ((self.backend.key, self.keys), (self.backend.button, self.buttons)):
            for value in sorted(active):
                try:
                    release(value, False)
                    active.remove(value)
                except OSError as exc:
                    errors.append(exc)
        if errors:
            raise errors[0]


class _Mouse(ctypes.Structure):
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('data', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]


class _Keyboard(ctypes.Structure):
    _fields_ = [('key', wintypes.WORD), ('scan', wintypes.WORD), ('flags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]


class _InputData(ctypes.Union):
    _fields_ = [('mouse', _Mouse), ('key', _Keyboard)]


class _Input(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('data', _InputData)]


class WindowsInput:
    def __init__(self, display=None, desktop=None):
        self.display = display
        self.desktop = desktop
        self._user32 = ctypes.WinDLL('user32', use_last_error=True)
        self._user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int)
        self._user32.SendInput.restype = wintypes.UINT

    def _send(self, value):
        if self._user32.SendInput(1, ctypes.byref(value), ctypes.sizeof(value)) != 1:
            raise OSError('Windowsが入力を受け付けませんでした。')

    def move(self, x, y):
        flags = 0x8001
        if self.display is not None and self.desktop is not None:
            x, y = map_virtual_point(x, y, self.display, self.desktop)
            flags |= 0x4000
        self._send(_Input(0, _InputData(mouse=_Mouse(x, y, 0, flags, 0, 0))))

    def button(self, name, pressed):
        flags = {'left': (0x0004, 0x0002), 'right': (0x0010, 0x0008)}[name]
        self._send(_Input(0, _InputData(mouse=_Mouse(0, 0, 0, flags[pressed], 0, 0))))

    def key(self, key, pressed):
        flags = (0 if pressed else 0x0002) | (0x0001 if key in EXTENDED else 0)
        self._send(_Input(1, _InputData(key=_Keyboard(key, 0, flags, 0, 0))))

    def text(self, value):
        encoded = value.encode('utf-16-le')
        events = [
            _Input(1, _InputData(key=_Keyboard(0, unit, flags, 0, 0)))
            for unit, in struct.iter_unpack('<H', encoded)
            for flags in (0x0004, 0x0006)
        ]
        batch = (_Input * len(events))(*events)
        sent = self._user32.SendInput(len(batch), batch, ctypes.sizeof(_Input))
        if sent != len(batch):
            if sent % 2:
                self._send(batch[sent])
            raise OSError('Windowsが文字入力を受け付けませんでした。')

    def wheel(self, steps):
        self._send(_Input(0, _InputData(mouse=_Mouse(0, 0, (steps * 120) & 0xFFFFFFFF, 0x0800, 0, 0))))
