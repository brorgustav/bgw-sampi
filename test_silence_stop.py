"""Exercise the actual capture path with different inputs and take owners."""
import unittest
import numpy as np

from bank import Bank
from input_router import Inputs
import record_feedback


class SilenceStop(unittest.TestCase):
    def test_wait_pre_roll_and_new_transient(self):
        b = Bank(1000, 16, 1000, preroll_ms=12, trim_db=-30, silence_ms=50)
        b.capture(np.full(12, 3000, np.int16), 1)
        b.record(0)
        b.capture(bytes(120), 1)
        self.assertTrue(b.recording)
        b.capture(np.array([-32768] + [0]*49, np.int16), 1)
        self.assertTrue(b.recording)
        b.capture(np.array([3000] + [0]*49, np.int16), 1)
        self.assertTrue(b.recording)
        self.assertTrue(b.take_clipped)
        b.capture(bytes(2), 1)
        self.assertFalse(b.recording)
        self.assertIn('silence', b.live_notice)
        self.assertEqual(b.lengths[0], b.last + 20)
        self.assertEqual(len(b.raw[1]), b.last + 50)

    def test_threshold_armed_and_button_rearm(self):
        b = Bank(48000, 256, 48000, preroll_ms=0, trigger_db=-30, silence_ms=100)
        r = b.record_button
        r.press(b, ('terminal', None), False)
        r.slot(b, 5)
        b.capture(bytes(12000), 1)
        self.assertTrue(b.armed)
        self.assertFalse(record_feedback.snapshot(b).silence_ms)
        b.capture(np.array([4000], np.int16), 1)
        b.silence_ms = 250
        self.assertEqual(record_feedback.snapshot(b).silence_ms, 100)
        b.capture(bytes(2*4799), 1)
        self.assertTrue(b.recording)
        b.capture(bytes(2), 1)
        self.assertIsNone(r.source)
        self.assertFalse(b.recording)
        r.press(b, 'gpio')
        r.slot(b, 2, ('pad', 2))
        b.capture(np.array([3000], np.int16), 1)
        self.assertEqual(b.silence_frames, 12000)
        b.capture(bytes(2*12000), 1)
        self.assertFalse(b.recording)
        self.assertIsNone(r.pad_key)

    def test_mic_apps_bluetooth_and_mixed_route(self):
        for mode in ('Mic', 'Apps', 'Bluetooth', 'Mix'):
            with self.subTest(mode=mode):
                b = Bank(44100, 128, 44100, preroll_ms=0, silence_ms=101)
                inputs = Inputs(b, 128, mode, None, None)
                b.record()
                side = int(mode in ('Apps', 'Bluetooth'))
                inputs.feed(side, np.array([4000], np.int16), 1)
                inputs.feed(side, bytes(2*4454), 1)
                self.assertTrue(b.recording)
                inputs.feed(side, bytes(2), 1)
                self.assertFalse(b.recording)
                self.assertEqual(b.lengths[0], 1+882)

    def test_disabled_raw_timed_and_resampling(self):
        sound = np.array([5000]+[0]*80, np.int16)
        for rate, trim, duration, owner in ((1000, -42, 0, 'manual'),
                                            (1000, 0, 20, 'manual'),
                                            (0, -42, 20, 'manual'),
                                            (1000, -42, 20, ('bar-take', 100)),
                                            (1000, -42, 20, 'resample')):
            with self.subTest(rate=rate, trim=trim, duration=duration, owner=owner):
                b = Bank(200, 16, rate, preroll_ms=0, trim_db=trim, silence_ms=duration)
                if owner == 'resample':
                    b.record_empty(owner, 0)
                    b._capture_take(sound)
                else:
                    b.record(0, owner)
                    b.capture(sound, 1)
                self.assertTrue(b.recording)
                self.assertFalse(record_feedback.snapshot(b).silence_ms)
                b.release(owner)
                self.assertFalse(b.recording)
