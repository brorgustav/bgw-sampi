from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from bank import Bank


class TakeSafety(unittest.TestCase):
    def test_disconnect_restores_trimmed_row_and_markers(self):
        b = Bank(512, 16, 1000, preroll_ms=0, trim_db=-30)
        b.record()
        b.capture(np.pad(np.arange(2000, 2030, dtype='i2'), (40, 30)), 1)
        b.release()
        b.trim(0, 'trim_start', 5)
        b.trim(0, 'trim_end', 21)
        b.pin_loop(0)
        row, pad = b.audio.rows[0], b.pads[0]
        expected = b.audio[0, :b.lengths[0]].copy()
        b.record()
        b.capture(np.full(70, 4000, 'i2'), 1)
        b.input_changed(False)
        self.assertIs(b.audio.rows[0], row)
        self.assertEqual(b.pads[0], pad)
        b.input_changed(True)
        b.record(1)
        b.capture(np.full(140, 5000, 'i2'), 1)
        b.release()
        np.testing.assert_array_equal(b.audio[0, :b.lengths[0]], expected)

    def test_wrapped_preroll_and_negative_trigger(self):
        b = Bank(256, 4, 1000, preroll_ms=7, trim_db=0, trigger_db=-20)
        b.capture(np.arange(1, 11, dtype='i2'), 1)
        b.record()
        with patch('bank.np.concatenate', side_effect=AssertionError):
            b.capture(np.array([11, 12, -32768, 14, 15], 'i2'), 1)
        np.testing.assert_array_equal(b.audio[0, :b.lengths[0]],
                                      [6, 7, 8, 9, 10, 11, 12, -32768, 14, 15])

    def test_oversized_stereo_callbacks(self):
        b = Bank(256, 8)
        b.input_gain = 200
        signal = np.array([-32768, 20000, 50] * 17, 'i2')
        b.record()
        b.capture(np.column_stack((signal, np.zeros_like(signal))), 2)
        b.release()
        self.assertEqual(b.peak, 32768)
        b.play()
        out = np.empty((55, 2), 'i2')
        b.render(out, 2)
        expected = np.pad(np.clip(signal.astype(int)*2, -32768, 32767), (0, 4))
        for channel in out.T:
            np.testing.assert_array_equal(channel, expected)

    def test_muted_gate_advances_and_releases_without_resampling(self):
        b = Bank(256, 8)
        b.sample_rate = 1000
        b.pads[0] = replace(b.pads[0], mode='gate', release=4)
        b.audio[0, :64] = np.arange(1, 65)
        b.lengths[0] = b.positions[0] = 64
        b.chromatic = 0
        b.max_voices = 2
        for note in (60, 61, 60, 62):
            b.midi(SimpleNamespace(type='note_on', note=note, velocity=127))
        self.assertEqual([key[-1] for key in b.voices], [60, 62])
        b.mute.add(0)
        out = np.ones(8, 'i2')
        with patch.object(b.interpolator, 'render', side_effect=AssertionError):
            b.render(out, 1)
            self.assertFalse(out.any())
            for key, (_, pos, step, env) in list(b.voices.items()):
                self.assertEqual(pos, 8*step)
                self.assertEqual(env.age, 8)
                b.midi(SimpleNamespace(type='note_off', note=key[-1], velocity=0))
            b.render(out[:4], 1)
            self.assertFalse(b.voices)

    def test_raw_restore_survives_reuse_and_late_gain(self):
        from unittest.mock import Mock
        b = Bank(12000, 256, 48000, preroll_ms=0)
        b.normalize = True
        b.processing = Mock()
        signal = np.pad(np.full(9000, 1000, 'i2'), (500, 1200))
        b.record()
        b.capture(signal, 1)
        b.release()
        worker, slot, token = b.processing.submit.call_args.args
        raw = b.original
        self.assertTrue(b.restore(raw=True))
        self.assertIs(b.audio.rows[0], raw)
        worker(slot, token)
        b.record(1)
        b.capture(np.full(11000, 2000, 'i2'), 1)
        b.release()
        np.testing.assert_array_equal(b.audio[0, :b.lengths[0]], signal)

    def test_edit_undo_restores_offset_view_without_copy(self):
        b = Bank(512, 16, 1000, preroll_ms=0)
        b.record()
        b.capture(np.pad(np.arange(1000, 1030, dtype='i2'), (50, 60)), 1)
        b.release()
        row = b.audio.rows[0]
        expected = b.audio[0, :b.lengths[0]].copy()
        for action in ('reverse', 'normalize', 'delete'):
            with self.subTest(action=action):
                self.assertTrue(b.edit(0, action))
                self.assertIs(b.spare, row)
                if action == 'reverse':
                    np.testing.assert_array_equal(b.audio[0, :len(expected)], expected[::-1])
                elif action == 'normalize':
                    self.assertGreater(b.audio[0, :len(expected)].max(), expected.max())
                else:
                    self.assertEqual(b.lengths[0], 0)
                self.assertTrue(b.restore())
                self.assertIs(b.audio.rows[0], row)
                np.testing.assert_array_equal(b.audio[0, :b.lengths[0]], expected)

    def test_quiet_normalization_does_not_expose_spare_audio(self):
        b = Bank(128, 16)
        b.record()
        b.capture(np.full(80, 12, 'i2'), 1)
        b.release()
        b.spare.fill(30000)
        b.edit(0, 'normalize')
        self.assertTrue(np.all(b.audio[0, :80] == 12))
