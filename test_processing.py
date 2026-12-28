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
        self.assertTrue(b.restore())
        self.assertEqual(b.lengths[4], 0)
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

    def test_cancel_arm_preserves_sample_and_undo(self):
        b = Bank(1000, 64, 1000, trigger_db=-20)
        b.audio[2, 0] = 123
        b.lengths[2] = 1
        b.previous = (1, np.array([45], dtype=np.int16))
        b.record(2, 'terminal')
        b.capture(np.full(64, 3000, dtype=np.int16), 1)
        b.release('other')
        self.assertTrue(b.armed)
        b.release('terminal')
        self.assertFalse(b.recording)
        self.assertEqual(b.version, 0)
        self.assertEqual(b.audio[2, 0], 123)
        self.assertTrue(b.restore())

    def test_trigger_inside_block_with_history_and_undo(self):
        b = Bank(1000, 64, 1000, trigger_db=-20, preroll_ms=4, trim_db=0)
        b.record(3)
        b.capture(np.arange(6, dtype=np.int16), 1)
        b.capture(np.array([6, 7, -32768, 9], dtype=np.int16), 1)
        self.assertFalse(b.armed)
        b.release()
        self.assertEqual(b.lengths[3], 6)
        self.assertEqual(b.audio[3,:6].tolist(), [4, 5, 6, 7, -32768, 9])
        self.assertTrue(b.restore())
        self.assertEqual(b.lengths[3], 0)

    def test_raw_trigger_after_gain_and_limit(self):
        b = Bank(2, 8, trigger_db=-20)
        b.input_gain = 200
        b.record()
        b.capture(np.array([20, 2000, 3000, 0], dtype=np.int16), 1)
        self.assertEqual(b.audio[0].tolist(), [4000, 6000])
        self.assertFalse(b.recording)

    def test_limit(self):
        b = self.b
        b.record()
        self.feed([0]*300 + [700]*10000)
        self.assertFalse(b.recording)
        self.assertEqual(b.lengths[0], 9730)
        b.play()
        block = np.zeros(256, dtype=np.int16)
        b.render(block, 1)
        # Tone starts at 3 ms, during the new 5 ms attack.
        self.assertEqual(block[30], 420)
        self.assertEqual(block[50], 700)
        self.assertTrue(b.restore(raw=True))
        self.assertEqual(b.lengths[0], 10000)
