import unittest
from types import SimpleNamespace
import numpy as np
from bank import Bank


class Sync(unittest.TestCase):
    def setUp(self):
        b = self.b = Bank(64, 32)
        b.set_sync(True)
        for i, size in enumerate([5, 2, 7]):
            b.record(i)
            b.capture(np.full(size, 10**i, dtype=np.int16), 1)
            b.release()

    def render(self, n):
        out = np.empty(n, dtype=np.int16)
        self.b.render(out, 1)
        return out.tolist()

    def test_queue_and_padding(self):
        b = self.b
        b.toggle_loop(0)
        self.assertEqual(self.render(3), [1]*3)
        b.toggle_loop(1)
        b.toggle_loop(2)
        self.assertEqual(self.render(22), [1,1]+([111,111,101,101,101,111,111,1,1,1]*2))
        b.toggle_loop(0)
        self.assertEqual(self.render(10), [110,110,100,100,100,110,110,0,0,0])
        b.stop()
        self.assertEqual(b.cycle, 0)
        self.assertTrue(b.sync)

    def test_retrigger_and_record(self):
        b = self.b
        b.toggle_loop(0)
        b.toggle_loop(1)
        self.assertEqual(self.render(3), [11,11,1])
        b.play(1)
        self.assertEqual(self.render(4), [11,11,11,11])
        b.record(0)
        b.capture(bytes(6), 1)
        self.assertEqual(self.render(5), [0,0,0,10,10])
        b.release()
        b.toggle_loop(1)
        self.assertEqual(b.cycle, 0)
        b.toggle_loop(0)
        self.assertEqual(b.cycle, 3)

    def test_cc_and_cancel(self):
        self.b.cc_mode = 'value'
        b = self.b
        off = SimpleNamespace(type='control_change', control=80, value=0)
        b.toggle_loop(0)
        self.render(1)
        b.toggle_loop(1)
        b.midi(off)
        self.assertTrue(b.sync)
        b.toggle_loop(1)
        self.assertEqual(self.render(15), [1]*15)
        b.stop()
        b.midi(off)
        self.assertFalse(b.sync)
        off.value = 127
        b.midi(off)
        self.assertTrue(b.sync)

    def test_edges(self):
        b = self.b
        b.edge_frames = 3
        b.audio[3,:12] = 100
        b.positions[3] = b.lengths[3] = 12
        before = b.audio.copy()
        b.toggle_loop(3)
        self.assertEqual(self.render(15), [0,50]+[100]*8+[50,0,0,50,100])
        np.testing.assert_array_equal(b.audio, before)

    def test_ten_minutes(self):
        rate, period = 48000, 48013
        b = Bank(period, 1024)
        b.set_sync(True)
        b.edge_frames = 48
        for i in range(2):
            b.lengths[i] = b.positions[i] = period - i*100
            b.audio[i, 200] = i+1
        b.toggle_loop(0)
        block = np.empty(1024, dtype=np.int16)
        b.render(block, 1)
        b.toggle_loop(1)
        frames = 1024
        expected = period + 200
        while frames < rate*600:
            n = min((127,256,1024)[frames%3], rate*600-frames)
            b.render(block[:n], 1)
            if frames <= expected < frames+n:
                self.assertEqual(block[expected-frames], 3)
                expected += period
            frames += n
        self.assertEqual(b.clock, rate*600)
        self.assertGreaterEqual(expected, frames)
