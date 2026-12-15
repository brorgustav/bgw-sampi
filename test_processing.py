import unittest
import numpy as np
from bank import Bank


class Processing(unittest.TestCase):
    def setUp(self):
        self.b = Bank(10000, 256, 10000)

    def feed(self, values):
        self.b.capture(np.array(values, dtype=np.int16), 1)

    def test_preroll_trim_and_recovery(self):
        b = self.b
        self.feed([500]*100 + [0]*500)
        self.feed([0]*50 + [-32768]*20)
        b.record(4)
        self.feed([600]*80 + [0]*300)
        b.release()
        self.assertEqual(b.lengths[4], 30+100+200)
        self.assertEqual(b.audio[4, 30], -32768)
        b.record(4)
        self.feed([1000]*100)
        b.release()
        self.assertEqual(b.audio[4, 0], 0)
        self.assertEqual(b.audio[4, 99], 0)
        self.assertEqual(b.audio[4, 50], 1000)
        self.assertTrue(b.restore(raw=True))
        self.assertTrue(np.all(b.audio[4, :100] == 1000))
        self.assertTrue(b.restore())
        self.assertEqual(b.audio[4, 30], -32768)
        self.assertFalse(b.restore())

    def test_quiet_and_empty(self):
        b = self.b
        b.record()
        self.feed([10]*400)
        b.release()
        self.assertEqual(b.lengths[0], 400)
        b.record()
        self.assertFalse(b.restore())
        b.release()
        self.assertEqual(b.lengths[0], 400)

    def test_trim_threshold_and_history(self):
        for db, expected in ((0, 500), (-42, 231), (-60, 331)):
            b = Bank(10000, 256, 10000, preroll_ms=20, trim_db=db)
            self.assertEqual(len(b.history), 200)
            b.capture(np.array([0]*200 + [-100] + [0]*99, dtype=np.int16), 1)
            b.record()
            b.capture(np.array([-32768] + [0]*299, dtype=np.int16), 1)
            b.release()
            self.assertEqual(b.lengths[0], expected)
            self.assertTrue(b.restore(raw=True))
            self.assertEqual(b.audio[0, 100], -100)
            self.assertEqual(b.audio[0, 200], -32768)

    def test_limit(self):
        b = self.b
        b.record()
        self.feed([0]*300 + [700]*10000)
        self.assertFalse(b.recording)
        self.assertEqual(b.lengths[0], 9730)
        b.play()
        block = np.zeros(256, dtype=np.int16)
        b.render(block, 1)
        self.assertEqual(block[30], 700)
        self.assertTrue(b.restore(raw=True))
        self.assertEqual(b.lengths[0], 10000)
