import time
import unittest
from unittest.mock import patch
import numpy as np
from bank import Bank
import panel_view
import physical_controls
import record_feedback
from test_standalone import fixture


class Feedback(unittest.TestCase):
    def test_wait_does_not_show_old_sample_length(self):
        b = Bank(64,8,48000,trigger_db=-12,preroll_ms=0)
        b.lengths[2] = 50
        b.record(2)
        take = record_feedback.snapshot(b)
        self.assertEqual((take.state,take.percent), ('WAIT',0))
        b.capture(np.full(4,-32768,np.int16),1)
        self.assertTrue(record_feedback.snapshot(b).clipped)

    def test_pre_roll_clipping_and_short_take(self):
        b = Bank(64, 8, 48000, preroll_ms=10)
        b.capture(np.zeros(12, np.int16), 1)
        b.capture(np.array([1]*2 + [-32768] + [1]*5, np.int16), 1)
        b.record(0)
        self.assertTrue(record_feedback.snapshot(b).clipped)
        b.release()
        b.capture(np.array([1]*4+[32767]*4, np.int16), 1)
        b.record(1, ('bar-take', 4))
        self.assertFalse(b.take_clipped or b.recording)
        self.assertEqual(b.lengths[1], 4)

    def test_resample_warning_stays_distinct_from_mic(self):
        b = Bank(64, 8, 48000)
        b.record_empty('resample', 0)
        b._capture_take(np.array([-32768]*4, np.int16))
        now = time.monotonic()
        self.assertEqual(record_feedback.warning(b, now), 'MIX CLIP')
        b.release('resample')
        self.assertEqual(record_feedback.warning(b, now+2), 'MIX CLIP')
        self.assertEqual(record_feedback.warning(b, now+4), '')

    def test_timed_take_and_final_partial_block(self):
        b = Bank(64,8,48000,preroll_ms=0)
        b.record(0,('bar-take',8))
        b.capture(np.ones(4,np.int16),1)
        self.assertEqual(record_feedback.snapshot(b).percent,50)
        b.capture(np.array([1]*4+[32767]*4,np.int16),1)
        self.assertFalse(b.recording)
        self.assertFalse(b.take_clipped)
        self.assertEqual(b.lengths[0],8)

    def test_clip_held_until_take_ends_and_reset(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        p.page = 'Recording'
        b.record(6)
        b.capture(np.full(8,32767,np.int16),1)
        b.capture(np.zeros(50,np.int16),1)
        now = time.monotonic()
        screen = panel_view.snapshot(p,now)
        self.assertTrue(screen.clipped)
        self.assertIn('CLIP',panel_view.compact(screen,p.display)[0])
        self.assertTrue(physical_controls.indicators(b,now)['Clip'])
        with patch('bank.time.monotonic',return_value=now):
            b.release()
        self.assertEqual(record_feedback.warning(b,now+2),'IN CLIP')
        self.assertEqual(record_feedback.warning(b,now+4),'')
        b.record(6)
        self.assertEqual(record_feedback.warning(b,now+1),'')
        b.output_clip_until = now+2
        self.assertEqual(record_feedback.warning(b,now+1),'OUT CLIP')
