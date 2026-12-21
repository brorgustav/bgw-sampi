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

    def test_gate_double_latch_and_swap(self):
        b, r = self.b, self.r
        def down(t):
            self.clock.return_value = t
            r.press(b, 'gpio')
        def up(t):
            self.clock.return_value = t
            r.release(b, 'gpio')
        down(0)
        self.assertFalse(b.recording)
        b.trigger(3)
        self.assertEqual(b.target, 3)
        b.capture(bytes(8), 1)
        up(1)
        self.assertFalse(b.recording)
        down(2); up(2.1); down(2.2); up(2.3)
        b.trigger(4); b.capture(bytes(8), 1)
        self.assertEqual(b.target, 4)
        down(3); up(3.1)
        self.assertFalse(b.recording)
        down(4); up(6.99)
        self.assertFalse(r.latch_default)
        down(8); up(11)
        self.assertTrue(r.latch_default)
        down(12); up(12.1); b.trigger(5); b.capture(bytes(8), 1)
        self.assertTrue(b.recording)
        down(13); up(13.1)
        down(14); up(14.1); down(14.2); b.trigger(6); b.capture(bytes(8), 1)
        up(14.4)
        self.assertFalse(b.recording)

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
