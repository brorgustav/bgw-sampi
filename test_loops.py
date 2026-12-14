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
        msg = SimpleNamespace(type='note_on', note=67, velocity=100)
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
