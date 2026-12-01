import unittest

from remote_input import (EVENT, MAX_EVENTS, KEY_DOWN, KEY_UP, LEFT_DOWN, MOVE, RELEASE, WHEEL,
                          InputBuffer, InputSession, decode_batch, virtual_key)


class Recorder:
    def __init__(self):
        self.events = []

    def move(self, x, y):
        self.events.append(('move', x, y))

    def key(self, code, down):
        self.events.append(('key', code, down))

    def button(self, name, down):
        self.events.append(('button', name, down))

    def wheel(self, steps):
        self.events.append(('wheel', steps))


class InputTest(unittest.TestCase):
    def test_decoder_rejects_malformed_batches_and_unsupported_keys(self):
        valid = [(MOVE, 0, 65535), (KEY_DOWN, ord('A'), 0)]
        self.assertEqual(decode_batch(b''.join(EVENT.pack(*item) for item in valid)), valid)
        for data in (b'', b'\x01', EVENT.pack(99, 0, 0), EVENT.pack(KEY_DOWN, 0x5B, 0),
                     EVENT.pack(KEY_UP, ord('A'), 1), EVENT.pack(MOVE, 2, 3) * (MAX_EVENTS + 1)):
            with self.assertRaises(ValueError):
                decode_batch(data)

    def test_move_coalesces_without_reordering_transitions(self):
        pending = InputBuffer()
        pending.add(MOVE, 10, 20)
        pending.add(MOVE, 20, 30)
        pending.add(LEFT_DOWN, 25, 35)
        pending.add(MOVE, 40, 50)
        self.assertEqual(pending.take(), [(MOVE, 20, 30), (LEFT_DOWN, 25, 35), (MOVE, 40, 50)])
        for _ in range(2 * MAX_EVENTS + 1):
            pending.add(KEY_DOWN, ord('A'))
        self.assertEqual(pending.take(), [(RELEASE, 0, 0)])

    def test_pressed_inputs_are_released_once(self):
        recorder = Recorder()
        session = InputSession(recorder)
        session.handle(KEY_UP, ord('B'), 0)
        session.handle(LEFT_DOWN, 100, 200)
        session.handle(MOVE, 300, 400)
        session.handle(WHEEL, 2, 0)
        session.handle(KEY_DOWN, ord('A'), 0)
        session.release()
        session.release()
        self.assertEqual(recorder.events, [('move', 100, 200), ('button', 'left', True),
                                          ('move', 300, 400), ('wheel', -2), ('key', ord('A'), True),
                                          ('key', ord('A'), False), ('button', 'left', False)])
        self.assertEqual(virtual_key('A'), ord('A'))
        self.assertEqual(virtual_key('parenleft'), ord('9'))
        self.assertIsNone(virtual_key('Super_L'))
