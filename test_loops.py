from types import SimpleNamespace
import unittest
import numpy as np
from bank import Bank


class Loops(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 16)
        self.take(0, [1,2,3,4,5])
        self.take(15, [10])

    def take(self, i, data):
        self.b.record(i)
        self.b.capture(np.array(data, dtype=np.int16), 1)
        self.b.release()

    def render(self, frames):
        out = np.empty((frames,2), dtype=np.int16)
        self.b.render(out, 2)
        self.assertEqual(out[:,0].tolist(), out[:,1].tolist())
        return out[:,0].tolist()

    def test_terminal_loop_toggles_on_digits_fkeys_and_calculator(self):
        import curses
        from samples import Pad
        from terminal_ui import Controls
        b = self.b
        b.pads[0] = Pad(mode='loop')
        c = Controls(b, SimpleNamespace(level=80))
        c.select(0)
        for sync in (False, True):
            self.assertTrue(b.set_sync(sync))
            for calc, key in [(False, '1'), (False, curses.KEY_F1), (True, '1')]:
                c.calculator = calc
                if b.looping[0]:
                    c.press(key)
                    self.assertFalse(b.looping[0])
                    self.assertEqual(self.render(3), [0]*3)
                c.press(key)
                self.assertEqual(self.render(3), [1, 2, 3])
                self.assertTrue(b.looping[0])
            # A restarted loop plays from the beginning and stays in time.
            self.render(2)
            for _ in range(100):
                self.assertEqual(self.render(15), [1, 2, 3, 4, 5]*3)
            c.press('l')
            self.assertEqual(self.render(5), [0]*5)

    def test_continuity(self):
        self.b.play(0)
        self.assertEqual(self.render(2), [1,2])
        self.b.toggle_loop()
        self.assertEqual(self.render(3), [3,4,5])
        self.assertEqual(self.render(13), [1,2,3,4,5]*2+[1,2,3])
        self.assertEqual(self.render(1), [4])
        self.b.play(0)
        self.assertEqual(self.render(2), [1,2])
        self.b.toggle_loop()
        self.assertEqual(self.render(3), [0]*3)

    def test_live_loop_pauses_on_press_restarts_and_ignores_note_off(self):
        from samples import Pad
        for sync in (False, True):
            for mode in ('gate','one-shot','loop'):
                with self.subTest(sync=sync, mode=mode):
                    b = self.b
                    b.stop()
                    b.pads[0] = Pad(mode=mode)
                    b.set_sync(sync)
                    b.toggle_loop(0)
                    self.assertTrue(all(self.render(3)))
                    for velocity, playing in ((127,False),(0,False),(127,True),(0,True)):
                        b.midi(SimpleNamespace(type='note_on', channel=0, note=48,
                                               velocity=velocity), 'USB')
                        self.assertEqual(b.looping[0], playing)
                        self.assertEqual(all(self.render(48)), playing)
                        self.assertEqual(b.pads[0].mode, mode)
                    b.toggle_loop(0)
                    self.assertFalse(any(self.render(8)))
                    self.assertFalse(b.loop_ready)

    def test_live_loop_ready_is_per_pad_and_cleared_on_stop_or_replacement(self):
        from samples import put, Pad
        b = self.b
        b.toggle_loop(0)
        b.trigger(0)
        self.assertIn(0, b.loop_ready)
        b.trigger(15)
        self.assertFalse(b.looping[15])
        b.trigger(0)
        self.assertTrue(b.looping[0])
        b.trigger(0)
        b.stop()
        self.assertFalse(b.loop_ready)
        b.toggle_loop(0)
        b.trigger(0)
        put(b,0,np.full(5,9,'i2'),Pad(),100)
        b.trigger(0)
        self.assertFalse(b.looping[0])
        self.assertEqual(self.render(7),[9]*5+[0,0])

    def test_layers_and_record(self):
        self.assertFalse(self.b.toggle_loop(1))
        self.b.toggle_loop(0)
        self.b.toggle_loop(15)
        self.assertEqual(self.render(5), [11,12,13,14,15])
        self.b.record(0)
        self.b.capture(bytes(10), 1)
        self.assertFalse(self.b.toggle_loop(0))
        self.assertEqual(self.render(16), [10]*16)
        self.b.stop()
        self.assertFalse(any(self.b.looping))
        self.assertEqual(self.render(4), [0]*4)

    def test_midi(self):
        msg = SimpleNamespace(type='note_on', note=79, velocity=100)
        self.b.midi(msg)
        msg.velocity = 0
        self.b.midi(msg)
        self.assertEqual(self.render(8), [10]*8)
        msg.velocity = 1
        self.b.midi(msg)
        self.assertEqual(self.render(8), [0]*8)

    def test_restore_cancels_loop(self):
        self.take(1,[7])
        self.b.toggle_loop(1)
        self.b.restore()
        self.assertFalse(self.b.looping[1])
        self.assertEqual(self.render(3), [0]*3)
