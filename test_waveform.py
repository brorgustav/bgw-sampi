"""Waveform auto-fit is visual only, including during live capture."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

import clip_editor
import input_view
import panel_view
import terminal_draw
import waveform
from test_standalone import fixture
from terminal_ui import Controls


class Preview(unittest.TestCase):
    def test_signed_extrema_silence_and_short_clips(self):
        for peak in (1, -3, 32767, -32768):
            samples = np.array([0, peak, 0], np.int16)
            samples.flags.writeable = False
            self.assertEqual(waveform.preview(samples, 0, 3, 3, 38).bars, (0, 38, 0))
            self.assertEqual(waveform.text(samples, 3), ' @ ')
        self.assertEqual(waveform.preview(np.zeros(4, 'i2'), 0, 4, 4, 100).bars, (0,)*4)
        self.assertEqual(waveform.preview(np.array([-1], 'i2'), 0, 1, 16, 7).bars, (7,)*16)
        self.assertIsNone(waveform.preview(None, 0, 0, 16, 7))

    def test_sub_column_cuts_align_with_the_terminal_markers(self):
        data = np.array([1, -2, 32767], 'i2')
        clip = waveform.preview(data, 0, 3, 7, 100, bounds=(1, 2))
        self.assertEqual(clip.bars[7//3], 100)
        self.assertEqual(clip.bars[7//3-1], 1)

    def test_exact_trim_even_inside_one_column_and_after_time_zoom(self):
        data = np.array([-32768, 0, -4, 0, 2, 0, 0, 1, 32767], 'i2')
        whole = waveform.preview(data, 0, 9, 3, 100)
        cut = waveform.preview(data, 0, 9, 3, 100, bounds=(2, 8), cache=whole)
        self.assertIs(cut.peaks, whole.peaks)
        self.assertEqual(cut.bars, (100, 50, 25))
        silent = waveform.preview(data, 0, 9, 3, 100, bounds=(5, 6), cache=cut)
        self.assertEqual(silent.bars[1], 0)
        zoom = waveform.preview(data, 3, 8, 5, 100, bounds=(2, 8), cache=cut)
        self.assertEqual(zoom.bars, (0, 100, 0, 0, 50))
        self.assertIs(zoom, waveform.preview(data, 3, 8, 5, 100, bounds=(2, 8), cache=zoom))
        changed = waveform.preview(np.zeros(9, 'i2'), 3, 8, 5, 100, bounds=(2, 8), cache=zoom)
        self.assertEqual(changed.bars, (0,)*5)

    def test_live_growth_keeps_single_frame_hits_and_only_reads_new_blocks(self):
        data = np.zeros(48003, 'i2')
        data[13337] = -4
        data[-1] = 8
        live = waveform.preview(data, 0, 36000, 110, 100, live=True)
        self.assertEqual(max(live.bars), 100)
        with patch.object(waveform, '_magnitudes', wraps=waveform._magnitudes) as scan:
            more = waveform.preview(data, 0, len(data), 110, 100, live=True, cache=live)
        self.assertLessEqual(len(scan.call_args.args[0]), len(data)-36000+128)
        self.assertEqual(max(more.bars[:-1]), 50)
        self.assertEqual(more.bars[-1], 100)
        stopped = waveform.preview(data, 0, len(data), 110, 100, cache=more)
        self.assertIsNone(stopped.blocks)
        self.assertEqual(stopped.bars[-1], 100)

    def test_small_displays_keep_the_last_peak(self):
        wave = (0,)*109 + (100,)
        self.assertEqual(waveform.fit_columns(wave, 37), (0,)*36 + (100,))
        view = panel_view.Screen('Waveform', 100, wave=wave)
        self.assertEqual(panel_view.compact(view, ('',''))[0], ' '*15+chr(7))


class TerminalPreview(unittest.TestCase):
    def setUp(self):
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = Controls(self.b, self.p.gain)

    def test_overview_and_editor_follow_trim_without_changing_samples(self):
        b = self.b
        b.audio[0, :12000] = 0
        b.audio[0, 299] = -32768
        b.audio[0, 7351] = -9
        original = b.audio[0, :12000].copy()
        b.trim(0, 'trim_start', 0)
        input_view.waveform(self.c, Mock(), 12, 80, 12000)
        self.assertNotEqual(self.c.overview[3][7351*78//12000], '@')
        b.trim(0, 'trim_start', 300)
        input_view.waveform(self.c, Mock(), 12, 80, 12000)
        self.assertEqual(self.c.overview[3][7351*78//12000], '@')
        self.c.clip.draw(Mock(), self.c)
        self.assertEqual(self.c.clip.preview.bars[7351*clip_editor.WIDTH//12000], 3)
        np.testing.assert_array_equal(original, b.audio[0, :12000])

    def test_recording_uses_real_input_level_and_fitted_bars(self):
        self.b.record(6)
        take = np.zeros(20001, 'i2')
        take[-2] = -13
        self.b.capture(take, 1)
        self.p.select_page('Recording')
        self.p.poll()
        frame = panel_view.snapshot(self.p, 0)
        self.assertEqual(frame.levels, (13,))
        self.assertFalse(frame.clipped)
        self.assertEqual(max(frame.wave), 100)
        win = Mock()
        win.getmaxyx.return_value = (32, 100)
        terminal_draw.draw(win, self.c, 12000, (0,0), '', False)
        self.assertTrue(any(c.args[0] == 3 and '@' in c.args[2] for c in win.addnstr.call_args_list))
        self.b.capture(np.array([-32768], 'i2'), 1)
        clipped = panel_view.snapshot(self.p, 0)
        self.assertTrue(clipped.clipped)
        self.assertEqual(max(clipped.wave), 100)
