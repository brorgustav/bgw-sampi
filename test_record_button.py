import unittest
from unittest.mock import patch
from types import SimpleNamespace
from bank import Bank
import grid_keys
from terminal_ui import Controls


class RecordGestures(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 16)
        self.r = self.b.record_button
        self.clock = patch('record_button.time.monotonic', return_value=0).start()
        self.addCleanup(patch.stopall)

    def test_gate_and_double_latch(self):
        b, r = self.b, self.r
        def down(t):
            self.clock.return_value = t
            r.press(b, 'gpio')
        def up(t):
            self.clock.return_value = t
            r.release(b, 'gpio')
        down(0)
        self.assertFalse(b.recording)
        b.trigger(3, key=("keys", 3))
        self.assertEqual(b.target, 3)
        b.capture(bytes(8), 1)
        up(1)
        self.assertTrue(b.recording)
        b.release_gate(("keys", 3))
        self.assertFalse(b.recording)
        down(2); up(2.1); down(2.2); up(2.3)
        b.trigger(4, key=("keys", 4)); b.capture(bytes(8), 1)
        b.release_gate(("keys", 4))
        self.assertEqual(b.target, 4)
        down(3); up(3.1)
        self.assertFalse(b.recording)
    def test_long_hold_does_not_change_single_press(self):
        b, r = self.b, self.r
        r.press(b, 'gpio')
        self.clock.return_value = 4
        r.press(b, 'gpio')  # duplicate down while held
        r.release(b, 'gpio')
        self.assertEqual(r.source, 'gpio')
        self.assertFalse(r.latched)
        self.assertFalse(b.recording)
        b.trigger(5, key=('keys', 5))
        b.capture(bytes(8), 1)
        b.release_gate(('keys', 5))
        self.assertFalse(b.recording)
        r.press(b, 'gpio')
        self.assertFalse(r.latched)

    def test_double_window_starts_on_press(self):
        for second, expected in ((.4, True), (.401, False)):
            with self.subTest(second=second):
                r = self.r
                r.reset()
                self.clock.return_value = 0
                r.press(self.b, 'gpio')
                self.clock.return_value = .35
                r.release(self.b, 'gpio')
                self.clock.return_value = second
                r.press(self.b, 'gpio')
                self.assertEqual(r.latched, expected)
                self.assertEqual(r.source, 'gpio' if expected else None)
                self.assertFalse(self.b.recording)

    def test_cancel_returns_to_pad_strip(self):
        c = Controls(self.b, SimpleNamespace(level=50))
        self.b.strip_index = 1
        c.press('r')
        self.clock.return_value = .5
        c.press('r')
        self.assertIsNone(self.r.source)
        self.assertFalse(self.r.strip)
        self.assertEqual(grid_keys.strip_key(self.b), 'pitch')
        self.assertFalse(self.b.recording)

    def test_terminal_double_press_only_arms(self):
        c = Controls(self.b, SimpleNamespace(level=50))
        c.press('r')
        self.assertTrue(self.r.strip)
        self.assertFalse(self.r.latched)
        self.clock.return_value = .25
        c.press('r')
        self.assertTrue(self.r.latched)
        self.assertFalse(self.b.recording)

    def test_numpad_release_and_latch(self):
        import calculator
        import controllers
        from pad_navigation import Router
        c = Controls(self.b, SimpleNamespace(level=50), True)
        router = Router(controllers.Hub(c, '', False, []), {'nav_enabled': True})
        pad = controllers.profile('test', True)
        def send(key, release=False, source='pad:a'):
            router.handle((calculator.KeyUp(key) if release else key, pad, source), self.clock.return_value)
        for latch in (False, True):
            send('Enter')
            send('Enter', True)
            if latch:
                self.clock.return_value += .2
                send('Enter')
                send('Enter', True)
            self.assertFalse(self.b.recording)
            send('3')
            self.assertEqual(self.b.target, 2)
            self.b.capture(bytes(8), 1)
            send('3', True, 'pad:b')
            send('4', True)
            self.assertTrue(self.b.recording)
            send('3', True)
            self.assertEqual(self.b.recording, latch)
            if latch:
                send('Enter')
                send('Enter', True)
            self.assertFalse(self.b.recording)
            self.assertIsNone(self.r.source)
            self.assertEqual(self.b.lengths[2], 4)
            self.clock.return_value += 1

    def test_mixed_controllers_and_auto_finish(self):
        b = self.b
        c = Controls(b, SimpleNamespace(level=50))
        c.press('r')
        b.midi(SimpleNamespace(type='note_on', channel=1, note=50, velocity=100), 'BLE')
        b.capture(bytes(8), 1)
        b.midi(SimpleNamespace(type='note_off', channel=0, note=50), 'BLE')
        self.assertTrue(b.recording)
        b.disconnect('BLE')
        self.assertFalse(b.recording)
        self.assertIsNone(self.r.source)
        c.press('r')
        b.trigger(2, key=('pad', '3'))
        b.capture(bytes(256), 1)
        self.assertFalse(b.recording)
        self.assertIsNone(self.r.pad_key)
        self.assertIsNone(self.r.source)

    def test_release_while_waiting_preserves_sample(self):
        b = Bank(128, 16, 48000, trigger_db=-30)
        b.lengths[2] = 8
        b.record_button.press(b, 'gpio')
        b.record_button.release(b, 'gpio')
        b.trigger(2, key=('pad', '3'))
        self.assertTrue(b.armed)
        b.release_gate(('pad', '3'))
        self.assertFalse(b.recording)
        self.assertEqual(b.lengths[2], 8)

    def test_midi_double_tap_latch(self):
        def pedal(value):
            self.b.midi(SimpleNamespace(type='control_change', channel=0,
                                        control=64, value=value), 'USB')
        for t in (0, .2):
            self.clock.return_value = t
            pedal(127)
            pedal(0)
        self.b.midi(SimpleNamespace(type='note_on', channel=0, note=51, velocity=100), 'USB')
        self.b.capture(bytes(10), 1)
        self.b.midi(SimpleNamespace(type='note_off', channel=0, note=51), 'USB')
        self.assertEqual(self.b.target, 3)
        pedal(127)
        pedal(0)
        self.assertFalse(self.b.recording)
        self.assertEqual(self.b.lengths[3], 5)

    def test_terminal_strip(self):
        b = self.b
        c = Controls(b, SimpleNamespace(level=50))
        c.press('r')
        self.assertFalse(b.recording)
        self.assertEqual(grid_keys.strip_parts(c)[0], 'REC')
        grid_keys.move_strip(c, 1, 0)
        self.assertEqual(grid_keys.strip_key(b), 'input_gain')
        c.press('2'); b.capture(bytes(8), 1); c.press('r')
        self.assertTrue(self.r.strip)
        c.press('2')
        self.assertFalse(self.r.strip)
        self.assertEqual(b.positions[1], 0)
